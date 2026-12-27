"""The shared engine behind the desktop app and the browser extension."""

import logging
import threading
import time
import uuid
from pathlib import Path
from typing import Literal

import numpy as np
from pydantic import BaseModel

from . import ai
from .config import Settings, get_api_key, load_settings, save_settings
from .db import Database
from .duplicates import find_duplicates, identical
from .embed import Backend, LexicalBackend, SemanticBackend, encode_cached
from .extract import Content, category_of, extract
from .fileops import FileMover, MoveError
from .folders import DUPLICATES_FOLDER, Snapshot, build_snapshot, list_files
from .naming import build_name, enforce_extension, readable, split_name
from .paths import data_dir

log = logging.getLogger(__name__)

CANDIDATES = 15
SHOWN = 4
INDEX_MAX_AGE = 600
ANALYSIS_MAX_AGE = 600
ANALYSIS_RETENTION = 30 * 86400
HISTORY_FOR_LEARNING = 300
SCAN_LIMIT = 1000
DUPLICATE_SCAN_LIMIT = 50_000

Origin = Literal["desktop", "extension"]


class Destination(BaseModel):
    path: str
    label: str
    score: float
    reason: str = ""


class Analysis(BaseModel):
    id: str
    path: str
    original_name: str
    suggested_name: str
    extension: str
    category: str
    summary: str
    confidence: Literal["high", "medium", "low"]
    engine: Literal["openai", "local"]
    warning: str | None = None
    destinations: list[Destination]


class ApplyItem(BaseModel):
    path: str
    new_name: str
    destination: str
    analysis_id: str | None = None


class ApplyResult(BaseModel):
    ok: bool
    path: str
    new_path: str | None = None
    op_id: int | None = None
    error: str | None = None


class HistoryEntry(BaseModel):
    id: int
    batch: str
    source: str
    old_path: str
    new_path: str
    status: str
    created: float


class Engine:
    def __init__(self, database: Database | None = None, settings: Settings | None = None):
        self.db = database or Database(data_dir() / "smartdrop.db")
        self.settings = settings or load_settings()
        self.mover = FileMover(self.db)
        self._backend: Backend = LexicalBackend()
        self._snapshot: Snapshot | None = None
        self._indexed_at = 0.0
        self._index_lock = threading.Lock()
        with self.db.transaction() as connection:
            connection.execute(
                "DELETE FROM analyses WHERE created < ?", (time.time() - ANALYSIS_RETENTION,)
            )

    # Index ---------------------------------------------------------------------------------

    def start(self) -> None:
        """Index folders now, and upgrade to the semantic model in the background."""
        threading.Thread(target=self._warm_up, daemon=True, name="warm-up").start()

    def _warm_up(self) -> None:
        self.refresh_index()
        try:
            backend = SemanticBackend()
        except ImportError:
            log.info("sentence-transformers is not installed; matching folders by words")
            return
        except Exception:
            log.exception("The semantic model could not be loaded; matching folders by words")
            return
        self._backend = backend
        self.refresh_index()

    def refresh_index(self) -> int:
        with self._index_lock:
            settings = self.settings
            snapshot = build_snapshot(settings.roots, settings.max_depth, self._backend, self.db)
            self._snapshot = snapshot
            self._indexed_at = time.monotonic()
            return len(snapshot.folders)

    def _current_snapshot(self) -> Snapshot:
        if self._snapshot is None:
            self.refresh_index()
        elif time.monotonic() - self._indexed_at > INDEX_MAX_AGE:
            self._indexed_at = time.monotonic()  # Stops parallel requests starting more scans.
            threading.Thread(target=self.refresh_index, daemon=True, name="reindex").start()
        return self._snapshot

    def status(self) -> dict:
        snapshot = self._snapshot
        return {
            "folders": len(snapshot.folders) if snapshot else 0,
            "matching": "semantic" if isinstance(self._backend, SemanticBackend) else "words",
            "ai": self.settings.ai_enabled and bool(get_api_key()),
        }

    def update_settings(self, settings: Settings) -> None:
        save_settings(settings)
        reindex = (settings.roots, settings.max_depth) != (
            self.settings.roots,
            self.settings.max_depth,
        )
        self.settings = settings
        with self.db.transaction() as connection:
            connection.execute("UPDATE analyses SET fingerprint = ''")
        if reindex:
            self.refresh_index()

    # Analysis ------------------------------------------------------------------------------

    def analyze(self, path: Path, source: str = "") -> Analysis:
        if path.is_symlink() or not path.is_file():
            raise MoveError("The file no longer exists.")
        stat = path.stat()
        fingerprint = f"{path}|{stat.st_size}|{stat.st_mtime_ns}|{bool(get_api_key())}"
        cached = self.db.rows(
            "SELECT result FROM analyses WHERE fingerprint = ? AND created > ?"
            " ORDER BY created DESC LIMIT 1",
            (fingerprint, time.time() - ANALYSIS_MAX_AGE),
        )
        if cached:
            return Analysis.model_validate_json(cached[0]["result"])

        settings = self.settings
        content = extract(path)
        category = category_of(path.name)
        # "Document" and "Other" describe almost any file, so they only blur the comparison.
        kind = "" if category in ("Document", "Other") else category
        query = " ".join(
            part
            for part in (content.title, readable(path.name), kind, source, content.text[:600])
            if part
        )
        snapshot = self._current_snapshot()
        ranked = self._rank(snapshot, query, path.parent)

        suggestion, warning = None, None
        api_key = get_api_key() if settings.ai_enabled else None
        if api_key:
            try:
                suggestion = ai.suggest(
                    settings,
                    api_key,
                    file={
                        "current_name": path.name,
                        "type": category,
                        "downloaded_from": source or None,
                        "embedded_title": content.title or None,
                        "excerpt": content.text or None,
                    },
                    folders=[destination.label for destination in ranked],
                    corrections=self._corrections(),
                )
            except ai.AIError as error:
                warning = f"{error} This suggestion was made on your computer instead."

        analysis = (
            self._from_ai(path, settings, suggestion, ranked)
            if suggestion
            else self._from_rules(path, settings, content, category, ranked, snapshot.backend)
        )
        analysis.warning = warning
        # A fallback is not cached, so trying again reaches OpenAI again.
        with self.db.transaction() as connection:
            connection.execute(
                "INSERT INTO analyses (id, path, fingerprint, query, result, created)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (
                    analysis.id,
                    str(path),
                    "" if warning else fingerprint,
                    query,  # Compared with the same kind of text when learning from this file.
                    analysis.model_dump_json(),
                    time.time(),
                ),
            )
        return analysis

    def _from_ai(
        self, path: Path, settings: Settings, suggestion: ai.Suggestion, ranked: list[Destination]
    ) -> Analysis:
        extension = split_name(path.name)[1]
        name = build_name(
            suggestion.title,
            extension,
            style=settings.naming_style,
            date=suggestion.date if settings.date_prefix else None,
        )
        learned = any(destination.reason for destination in ranked)
        for position, folder in enumerate(suggestion.folder_ids):
            ranked[folder].score += 0.5 - 0.1 * position
            ranked[folder].reason = ranked[folder].reason or "Matches the content"
        return Analysis(
            id=uuid.uuid4().hex,
            path=str(path),
            original_name=path.name,
            suggested_name=name or path.name,
            extension=extension,
            category=suggestion.category[:60],
            summary=suggestion.summary[:300],
            confidence=suggestion.confidence,
            engine="openai",
            destinations=self._shortlist(path, ranked, bool(suggestion.folder_ids) or learned),
        )

    def _from_rules(
        self,
        path: Path,
        settings: Settings,
        content: Content,
        category: str,
        ranked: list[Destination],
        backend: Backend,
    ) -> Analysis:
        extension = split_name(path.name)[1]
        title = _local_title(content, path.name, category)
        name = build_name(title, extension, style=settings.naming_style) if title else path.name
        best = ranked[0].score if ranked else 0
        return Analysis(
            id=uuid.uuid4().hex,
            path=str(path),
            original_name=path.name,
            suggested_name=name or path.name,
            extension=extension,
            category=category,
            summary="",
            confidence="medium" if best >= backend.confident else "low",
            engine="local",
            destinations=self._shortlist(path, ranked, best >= backend.suitable),
        )

    @staticmethod
    def _shortlist(path: Path, ranked: list[Destination], suitable: bool) -> list[Destination]:
        """Best folders plus the current one, which comes first when nothing else fits."""
        current = Destination(
            path=str(path.parent), label=f"{path.parent.name} (keep here)", score=0
        )
        best = sorted(ranked, key=lambda d: d.score, reverse=True)[:SHOWN]
        return [*best, current] if suitable else [current, *best]

    def _rank(self, snapshot: Snapshot, query: str, current: Path) -> list[Destination]:
        backend = snapshot.backend
        query_vector = encode_cached(backend, [query], self.db)[0]
        learned = self._learned(backend, query_vector)
        scores: dict[str, Destination] = {}
        if snapshot.folders:
            similarity = snapshot.vectors @ query_vector
            for index in np.argsort(-similarity)[: CANDIDATES + 1]:
                folder = snapshot.folders[index]
                scores[folder.path] = Destination(
                    path=folder.path, label=folder.label, score=float(similarity[index])
                )
        labels = {folder.path: folder.label for folder in snapshot.folders}
        for directory, boost in learned.items():
            entry = scores.setdefault(
                directory,
                Destination(
                    path=directory, label=labels.get(directory, directory), score=0
                ),
            )
            entry.score += boost
            entry.reason = "You chose this for similar files"
        scores.pop(str(current), None)
        return sorted(scores.values(), key=lambda d: d.score, reverse=True)[:CANDIDATES]

    # Learning ------------------------------------------------------------------------------

    def _learned(self, backend: Backend, query_vector: np.ndarray) -> dict[str, float]:
        """Folders chosen for similar files before, each with a boost of at most 0.6."""
        rows = self.db.rows(
            "SELECT query, final_dir FROM decisions WHERE kept_in_place = 0"
            " ORDER BY id DESC LIMIT ?",
            (HISTORY_FOR_LEARNING,),
        )
        if not rows:
            return {}
        similarity = encode_cached(backend, [row["query"] for row in rows], self.db) @ query_vector
        boosts: dict[str, float] = {}
        for row, score in zip(rows, similarity, strict=True):
            if score >= backend.neighbour_threshold and Path(row["final_dir"]).is_dir():
                total = boosts.get(row["final_dir"], 0) + 0.3 * float(score)
                boosts[row["final_dir"]] = min(0.6, total)
        return boosts

    def _corrections(self) -> list[dict]:
        rows = self.db.rows(
            "SELECT suggested_name, final_name FROM decisions WHERE suggested_name != final_name"
            " ORDER BY id DESC LIMIT 8"
        )
        return [{"suggested": r["suggested_name"], "chosen": r["final_name"]} for r in rows]

    def _remember(self, item: ApplyItem, final: Path, operation: int | None) -> None:
        rows = self.db.rows(
            "SELECT path, query, result FROM analyses WHERE id = ?", (item.analysis_id or "",)
        )
        if not rows:
            return
        analysis = Analysis.model_validate_json(rows[0]["result"])
        with self.db.transaction() as connection:
            connection.execute(
                "INSERT INTO decisions (operation_id, query, suggested_name, final_name,"
                " final_dir, kept_in_place, created) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    operation,
                    rows[0]["query"],
                    analysis.suggested_name,
                    final.name,
                    str(final.parent),
                    int(final.parent == Path(analysis.path).parent),
                    time.time(),
                ),
            )

    def forget_learning(self) -> None:
        with self.db.transaction() as connection:
            connection.execute("DELETE FROM decisions")

    # Changes -------------------------------------------------------------------------------

    def apply(self, items: list[ApplyItem], origin: Origin) -> list[ApplyResult]:
        batch = uuid.uuid4().hex
        return [self._apply_one(item, origin, batch) for item in items]

    def _apply_one(self, item: ApplyItem, origin: Origin, batch: str) -> ApplyResult:
        source, directory = Path(item.path), Path(item.destination)
        try:
            if not source.is_absolute() or not directory.is_absolute():
                raise MoveError("SmartDrop needs a full path.")
            if origin == "extension":
                self._check_extension_request(source, directory, item.analysis_id)
            name = enforce_extension(item.new_name, source.name)
            final, operation = self.mover.move(
                source, directory, name, batch=batch, origin=origin, analysis_id=item.analysis_id
            )
        except (MoveError, ValueError) as error:
            return ApplyResult(ok=False, path=item.path, error=str(error))
        self._remember(item, final, operation)
        return ApplyResult(ok=True, path=item.path, new_path=str(final), op_id=operation)

    def _check_extension_request(
        self, source: Path, directory: Path, analysis_id: str | None
    ) -> None:
        """The browser may only move a file it had analysed, to a folder it was offered."""
        rows = self.db.rows("SELECT path, result FROM analyses WHERE id = ?", (analysis_id or "",))
        if not rows or rows[0]["path"] != str(source):
            raise MoveError("Analyze this file again before saving it.")
        offered = Analysis.model_validate_json(rows[0]["result"]).destinations
        if str(directory) not in {destination.path for destination in offered}:
            raise MoveError("That folder was not one of the suggestions.")

    def undo(self, operation: int, origin: Origin = "desktop") -> Path:
        if origin == "extension":
            rows = self.db.rows("SELECT source FROM operations WHERE id = ?", (operation,))
            if not rows or rows[0]["source"] != "extension":
                raise MoveError("The browser can only undo its own changes.")
        restored = self.mover.undo(operation)
        with self.db.transaction() as connection:
            connection.execute("DELETE FROM decisions WHERE operation_id = ?", (operation,))
        return restored

    def undo_batch(self, batch: str) -> list[ApplyResult]:
        rows = self.db.rows(
            "SELECT id, new_path FROM operations WHERE batch = ? AND status = 'done'"
            " ORDER BY id DESC",
            (batch,),
        )
        results = []
        for row in rows:
            try:
                restored = self.undo(row["id"])
                results.append(
                    ApplyResult(ok=True, path=row["new_path"], new_path=str(restored))
                )
            except MoveError as error:
                results.append(ApplyResult(ok=False, path=row["new_path"], error=str(error)))
        return results

    def history(self, limit: int = 500) -> list[HistoryEntry]:
        rows = self.db.rows(
            "SELECT * FROM operations WHERE status IN ('done', 'undone')"
            " ORDER BY id DESC LIMIT ?",
            (limit,),
        )
        return [HistoryEntry.model_validate(dict(row)) for row in rows]

    # Folders and duplicates ----------------------------------------------------------------

    def list_files(self, folder: Path, recursive: bool) -> tuple[list[Path], bool]:
        return list_files(folder, recursive=recursive, limit=SCAN_LIMIT)

    def duplicates(self, folder: Path) -> tuple[list[list[Path]], bool]:
        files, truncated = list_files(folder, recursive=True, limit=DUPLICATE_SCAN_LIMIT)
        return find_duplicates(files), truncated

    def set_aside(self, folder: Path, keep: Path, extras: list[Path], batch: str) -> list[ApplyResult]:
        """Move confirmed copies of `keep` into a folder the user can review and delete."""
        results = []
        for extra in extras:
            try:
                if extra == keep or not identical(keep, extra):
                    raise MoveError("The files are no longer identical, so nothing was moved.")
                directory = folder / DUPLICATES_FOLDER
                directory.mkdir(exist_ok=True)
                final, operation = self.mover.move(
                    extra, directory, extra.name, batch=batch, origin="duplicates"
                )
                results.append(
                    ApplyResult(ok=True, path=str(extra), new_path=str(final), op_id=operation)
                )
            except (MoveError, OSError) as error:
                results.append(ApplyResult(ok=False, path=str(extra), error=str(error)))
        return results


def _local_title(content: Content, name: str, category: str) -> str:
    """The document's own title when it has a believable one, otherwise its tidied name."""
    if category in ("Document", "Presentation"):
        if _believable(content.title):
            return content.title
        for line in content.text.splitlines()[:15]:
            if _believable(line.lstrip("# ")):
                return line.lstrip("# ")
    if category in ("Installer", "Code"):
        return ""
    return readable(name)


def _believable(title: str) -> bool:
    title = title.strip()
    letters = sum(character.isalpha() for character in title)
    return (
        8 <= len(title) <= 120
        and len(title.split()) >= 2
        and letters >= 0.6 * len(title)
        and not title.lower().startswith(("microsoft word", "untitled", "http", "arxiv:"))
    )
