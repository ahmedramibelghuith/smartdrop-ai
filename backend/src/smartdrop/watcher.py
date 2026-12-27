"""Noticing finished downloads, including those that did not come from a browser."""

import threading
import time
from collections.abc import Callable
from pathlib import Path

from watchdog.events import FileSystemEvent, FileSystemEventHandler
from watchdog.observers import Observer

from .folders import UNFINISHED

SETTLE = 2.0  # A file counts as finished after this many seconds without a change.


class DownloadWatcher(FileSystemEventHandler):
    """Calls on_file from a background thread, once for each new finished file."""

    def __init__(self, folder: Path, on_file: Callable[[Path], None], settle: float = SETTLE):
        self._folder = folder
        self._on_file = on_file
        self._settle = settle
        self._pending: dict[Path, tuple[tuple[int, int] | None, float]] = {}
        self._lock = threading.Lock()
        self._stopping = threading.Event()
        self._observer = Observer()
        self._thread = threading.Thread(target=self._settle_loop, daemon=True, name="settle")

    def start(self) -> None:
        self._observer.schedule(self, str(self._folder), recursive=False)
        self._observer.start()
        self._thread.start()

    def stop(self) -> None:
        self._stopping.set()
        self._observer.stop()
        self._observer.join(5)
        self._thread.join(5)

    def on_created(self, event: FileSystemEvent) -> None:
        self._add(event, event.src_path)

    def on_moved(self, event: FileSystemEvent) -> None:
        # Browsers download to a temporary name, then rename it. A plain rename by the user
        # is not a new file.
        if str(event.src_path).lower().endswith(UNFINISHED):
            self._add(event, event.dest_path)

    def _add(self, event: FileSystemEvent, raw_path: str | bytes) -> None:
        path = Path(str(raw_path))
        if event.is_directory or path.name.startswith((".", "~$")):
            return
        if path.name.lower().endswith(UNFINISHED):
            return
        with self._lock:
            self._pending[path] = (None, time.monotonic())

    def _settle_loop(self) -> None:
        while not self._stopping.wait(min(0.5, self._settle / 2)):
            ready = []
            with self._lock:
                for path, (known, since) in list(self._pending.items()):
                    try:
                        stat = path.stat()
                    except OSError:
                        del self._pending[path]
                        continue
                    state = (stat.st_size, stat.st_mtime_ns)
                    if state != known:
                        self._pending[path] = (state, time.monotonic())
                    elif time.monotonic() - since >= self._settle and stat.st_size:
                        del self._pending[path]
                        ready.append(path)
            for path in ready:
                self._on_file(path)
