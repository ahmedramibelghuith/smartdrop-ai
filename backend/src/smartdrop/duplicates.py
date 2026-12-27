"""Finding files with identical content."""

import hashlib
from collections import defaultdict
from collections.abc import Iterable
from pathlib import Path

HEAD = 64 * 1024


def _digest(path: Path, limit: int | None = None) -> str | None:
    digest = hashlib.sha256()
    try:
        with path.open("rb") as file:
            if limit is not None:
                digest.update(file.read(limit))
            else:
                while chunk := file.read(1024 * 1024):
                    digest.update(chunk)
    except OSError:
        return None
    return digest.hexdigest()


def _group(paths: Iterable[Path], key) -> list[list[Path]]:
    groups: dict = defaultdict(list)
    for path in paths:
        value = key(path)
        if value is not None:
            groups[value].append(path)
    return [group for group in groups.values() if len(group) > 1]


def _size(path: Path) -> int | None:
    try:
        return path.stat().st_size or None  # Empty files are not useful duplicates.
    except OSError:
        return None


def _age(path: Path) -> tuple:
    try:
        modified = path.stat().st_mtime
    except OSError:
        modified = float("inf")
    return modified, len(str(path)), str(path)


def find_duplicates(paths: Iterable[Path]) -> list[list[Path]]:
    """Groups of identical files, oldest first. Compares size, then start, then everything."""
    result = []
    for same_size in _group(paths, _size):
        for same_start in _group(same_size, lambda p: _digest(p, HEAD)):
            for same in _group(same_start, _digest):
                result.append(sorted(same, key=_age))
    return sorted(result, key=lambda group: str(group[0]).lower())


def identical(a: Path, b: Path) -> bool:
    first = _digest(a)
    return first is not None and _size(a) == _size(b) and first == _digest(b)
