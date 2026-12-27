"""Running blocking calls off the interface thread."""

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal, Slot

from ..client import ServiceError


class _Job(QRunnable):
    def __init__(self, runner: "Tasks", work: Callable[[], Any], callbacks: tuple):
        super().__init__()
        self._runner, self._work, self._callbacks = runner, work, callbacks

    def run(self) -> None:
        done, failed = self._callbacks
        try:
            outcome = (done, self._work())
        except ServiceError as error:
            outcome = (failed, str(error))
        except Exception as error:
            outcome = (failed, f"Unexpected problem: {error}")
        try:
            self._runner.finished.emit(outcome)
        except RuntimeError:
            pass  # The window closed while the job was running.


class Tasks(QObject):
    """A small thread pool that delivers results on the interface thread."""

    finished = Signal(object)

    def __init__(self, parent: QObject, threads: int):
        super().__init__(parent)
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(threads)
        self.finished.connect(self._deliver, Qt.ConnectionType.QueuedConnection)

    def run(
        self,
        work: Callable[[], Any],
        done: Callable[[Any], None],
        failed: Callable[[str], None],
    ) -> None:
        self._pool.start(_Job(self, work, (done, failed)))

    def cancel_waiting(self) -> None:
        self._pool.clear()

    @Slot(object)
    def _deliver(self, outcome: tuple) -> None:
        callback, value = outcome
        callback(value)
