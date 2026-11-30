"""Own background threads and finish shutting down when the last one exits."""

from PyQt6.QtCore import QObject, QThread, pyqtSignal


class TaskGroup(QObject):
    changed = pyqtSignal()
    drained = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._tasks: dict[QThread, tuple[str, bool]] = {}
        self.closing = False

    def start(
        self, worker: QThread, label: str = "", *, cancellable: bool = False
    ) -> None:
        if self.closing:
            worker.deleteLater()
            return
        self._tasks[worker] = label, cancellable
        worker.finished.connect(self._finished)
        worker.start()

    def labels(self) -> list[str]:
        return sorted({label for label, _ in self._tasks.values() if label})

    def has_tasks(self) -> bool:
        return bool(self._tasks)

    def close(self) -> None:
        self.closing = True
        for worker, (_, cancellable) in self._tasks.items():
            if cancellable:
                worker.requestInterruption()
        self._publish()

    def _finished(self) -> None:
        worker = self.sender()
        worker.wait()
        del self._tasks[worker]
        worker.deleteLater()
        self._publish()

    def _publish(self) -> None:
        if self.closing:
            self.changed.emit()
            if not self._tasks:
                self.drained.emit()
