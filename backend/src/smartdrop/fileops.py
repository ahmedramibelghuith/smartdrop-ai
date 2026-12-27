"""Moving files without ever overwriting one, and undoing those moves."""

import errno
import os
import shutil
import time
import uuid
from pathlib import Path

from .db import Database
from .naming import split_name

MAX_PATH = 255


class MoveError(Exception):
    """A move that was refused or failed, with a message fit for the user."""


def _rename(source: Path, target: Path) -> None:
    """Rename within a drive, raising FileExistsError if the target exists."""
    if os.name == "nt":
        os.rename(source, target)
        return
    # POSIX rename silently replaces the target; link does not.
    os.link(source, target)
    os.unlink(source)


def _relocate(source: Path, target: Path) -> None:
    try:
        _rename(source, target)
        return
    except OSError as error:
        different_drive = error.errno == errno.EXDEV or getattr(error, "winerror", None) == 17
        if not different_drive:
            raise
    # Copy under a temporary name first, so a half-written file never looks finished.
    partial = target.with_name(f".smartdrop-{uuid.uuid4().hex}.part")
    try:
        shutil.copy2(source, partial)
        if partial.stat().st_size != source.stat().st_size:
            raise MoveError("The copy to the other drive was incomplete.")
        _rename(partial, target)
    finally:
        partial.unlink(missing_ok=True)
    try:
        source.unlink()
    except OSError:
        # The original is locked. Take the copy back rather than leave two files.
        target.unlink(missing_ok=True)
        raise


def _candidates(directory: Path, name: str):
    stem, extension = split_name(name)
    room = MAX_PATH - len(str(directory)) - len(extension) - 7
    if room < 8:
        raise MoveError("The destination path is too long for Windows.")
    stem = stem[:room].rstrip(" .")
    yield directory / f"{stem}{extension}"
    for number in range(2, 1000):
        yield directory / f"{stem} ({number}){extension}"


def _same_file(a: Path, b: Path) -> bool:
    try:
        return a.samefile(b)
    except OSError:
        return False


def _explain(error: OSError) -> str:
    if isinstance(error, PermissionError):
        return "The file is open in another program, or access is denied."
    if error.errno == errno.ENOSPC:
        return "The destination drive is full."
    return error.strerror or str(error)


class FileMover:
    def __init__(self, database: Database):
        self._db = database
        self._reconcile()

    def _reconcile(self) -> None:
        """Settle rows that a crash left as 'pending', by looking at the disk."""
        with self._db.transaction() as connection:
            for row in connection.execute("SELECT * FROM operations WHERE status = 'pending'"):
                moved = Path(row["new_path"]).exists() and not Path(row["old_path"]).exists()
                connection.execute(
                    "UPDATE operations SET status = ? WHERE id = ?",
                    ("done" if moved else "failed", row["id"]),
                )

    def move(
        self, source: Path, directory: Path, name: str, *, batch: str, origin: str,
        analysis_id: str | None = None,
    ) -> tuple[Path, int | None]:  # fmt: skip
        """Move and rename. Returns the new path, and the operation id if anything changed."""
        if source.is_symlink() or not source.is_file():
            raise MoveError("The file no longer exists.")
        if not directory.is_dir():
            raise MoveError("The destination folder no longer exists.")

        for target in _candidates(directory, name):
            if str(target) == str(source):
                return source, None
            if target.exists() and not _same_file(target, source):
                continue
            operation = self._begin(batch, analysis_id, origin, source, target)
            try:
                if target.exists():  # Same file: only the letter case differs.
                    os.rename(source, target)
                else:
                    _relocate(source, target)
            except FileExistsError:
                self._finish(operation, "failed")
                continue
            except OSError as error:
                self._finish(operation, "failed")
                raise MoveError(_explain(error)) from error
            except MoveError:
                self._finish(operation, "failed")
                raise
            self._finish(operation, "done")
            return target, operation
        raise MoveError("Too many files with that name already exist there.")

    def _begin(
        self, batch: str, analysis_id: str | None, origin: str, source: Path, target: Path
    ) -> int:
        with self._db.transaction() as connection:
            cursor = connection.execute(
                "INSERT INTO operations (batch, analysis_id, source, old_path, new_path, status,"
                " created) VALUES (?, ?, ?, ?, ?, 'pending', ?)",
                (batch, analysis_id, origin, str(source), str(target), time.time()),
            )
            return cursor.lastrowid

    def _finish(self, operation: int, status: str) -> None:
        with self._db.transaction() as connection:
            connection.execute(
                "UPDATE operations SET status = ? WHERE id = ?", (status, operation)
            )

    def undo(self, operation: int) -> Path:
        rows = self._db.rows("SELECT * FROM operations WHERE id = ?", (operation,))
        if not rows or rows[0]["status"] != "done":
            raise MoveError("This change was already undone.")
        old, new = Path(rows[0]["old_path"]), Path(rows[0]["new_path"])
        if not new.is_file():
            raise MoveError(f"{new.name} was moved or deleted since, so it cannot be undone.")
        if old.exists() and not _same_file(old, new):
            raise MoveError(f"Another file named {old.name} is now in the original place.")
        try:
            old.parent.mkdir(parents=True, exist_ok=True)
            if old.exists():
                os.rename(new, old)
            else:
                _relocate(new, old)
        except OSError as error:
            raise MoveError(_explain(error)) from error
        self._finish(operation, "undone")
        return old
