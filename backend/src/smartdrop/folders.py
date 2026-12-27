"""Indexing the user's existing folders and listing files to organise."""

import os
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .db import Database
from .embed import Backend, encode_cached
from .naming import readable

DUPLICATES_FOLDER = "_SmartDrop Duplicates"
MAX_FOLDERS = 3000
SAMPLE_FILES = 12

SKIP = {
    "node_modules", "__pycache__", "venv", "env", "site-packages", "$recycle.bin",
    "system volume information", "appdata", DUPLICATES_FOLDER.lower(),
}  # fmt: skip
# A folder holding one of these is a software project: never look inside or sort it.
PROJECT_MARKERS = {
    ".git", ".hg", ".svn", "package.json", "pyproject.toml", "requirements.txt", "cargo.toml",
    "go.mod", "pom.xml", "build.gradle", "cmakelists.txt", "makefile", "pyvenv.cfg",
}  # fmt: skip
UNFINISHED = (".crdownload", ".part", ".partial", ".tmp", ".download", ".opdownload")

_HIDDEN = 0x2 | 0x4  # Windows hidden and system attributes.


@dataclass(frozen=True)
class Folder:
    path: str
    label: str
    text: str


@dataclass(frozen=True)
class Snapshot:
    """Folders with their vectors, replaced as a whole when the index is refreshed."""

    backend: Backend
    folders: list[Folder]
    vectors: np.ndarray


def _hidden(entry: os.DirEntry) -> bool:
    if entry.name.startswith((".", "~$")):
        return True
    try:
        attributes = getattr(entry.stat(follow_symlinks=False), "st_file_attributes", 0)
    except OSError:
        return True
    return bool(attributes & _HIDDEN)


def _list(directory: Path) -> list[os.DirEntry]:
    try:
        with os.scandir(directory) as entries:
            return sorted(entries, key=lambda e: e.name.lower())
    except OSError:
        return []


def _is_project(entries: list[os.DirEntry]) -> bool:
    return any(entry.name.lower() in PROJECT_MARKERS for entry in entries)


def _subfolders(entries: list[os.DirEntry]) -> list[os.DirEntry]:
    return [
        entry
        for entry in entries
        if entry.is_dir(follow_symlinks=False)
        and not entry.is_junction()
        and entry.name.lower() not in SKIP
        and not _hidden(entry)
    ]


def _files(entries: list[os.DirEntry]) -> list[os.DirEntry]:
    return [
        entry
        for entry in entries
        if entry.is_file(follow_symlinks=False)
        and not _hidden(entry)
        and not entry.name.lower().endswith(UNFINISHED)
        and entry.name.lower() != "desktop.ini"
    ]


def scan_folders(roots: list[str], max_depth: int) -> list[Folder]:
    """Walk the roots breadth first, so the limit cuts deep folders rather than whole roots."""
    found: dict[str, Folder] = {}
    queue = [(Path(root), (Path(root).name or root,)) for root in roots]
    while queue and len(found) < MAX_FOLDERS:
        directory, parts = queue.pop(0)
        entries = _list(directory)
        if not directory.is_dir() or _is_project(entries) or str(directory) in found:
            continue
        samples = ", ".join(readable(entry.name) for entry in _files(entries)[:SAMPLE_FILES])
        # The root's own name says little about its subfolders, so it is left out for them.
        topic = " / ".join(parts[1:] or parts)
        found[str(directory)] = Folder(
            path=str(directory),
            label="/".join(parts),
            text=f"{topic}. {samples}" if samples else topic,
        )
        if len(parts) <= max_depth:
            queue += [(Path(e.path), (*parts, e.name)) for e in _subfolders(entries)]
    # A root such as Documents is a container, not a topic. Suggest it only when it has no
    # subfolders to suggest instead.
    parents = {str(Path(path).parent) for path in found}
    containers = {str(Path(root)) for root in roots} & parents
    return [folder for path, folder in found.items() if path not in containers]


def build_snapshot(
    roots: list[str], max_depth: int, backend: Backend, database: Database
) -> Snapshot:
    folders = scan_folders(roots, max_depth)
    vectors = encode_cached(backend, [folder.text for folder in folders], database)
    return Snapshot(backend, folders, vectors)


def list_files(folder: Path, *, recursive: bool, limit: int) -> tuple[list[Path], bool]:
    """Files a user would want sorted. The second value says whether the limit cut the list."""
    files: list[Path] = []
    queue = [folder]
    while queue:
        directory = queue.pop(0)
        entries = _list(directory)
        if directory != folder and _is_project(entries):
            continue
        for entry in _files(entries):
            if len(files) == limit:
                return files, True
            files.append(Path(entry.path))
        if recursive:
            queue += [Path(entry.path) for entry in _subfolders(entries)]
    return files, False
