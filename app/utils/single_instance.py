"""Single-instance enforcement for WSL Commander.

Uses a per-user file lock for ownership and a local socket for activation.

This prevents independent copies of the app from scheduling the same USB rules.
"""

import time
from collections.abc import Callable
from enum import Enum, auto
from hashlib import sha256
from pathlib import Path

from PyQt6.QtCore import QLockFile, QObject
from PyQt6.QtNetwork import QLocalServer, QLocalSocket

from app.utils.settings import settings_dir

_ACTIVATE_MSG = b"\x01"
_ACK = b"\x02"
_REJECT = b"\x03"


class InstanceOutcome(Enum):
    PRIMARY = auto()
    ACTIVATED = auto()


class InstanceStartupError(RuntimeError):
    pass


class SingleInstanceGuard(QObject):
    def __init__(self, activate: Callable[[], bool], *, directory: str | None = None):
        super().__init__()
        self._activate = activate
        location = Path(
            directory if directory is not None else settings_dir()
        ).resolve()
        self._lock = QLockFile(str(location / "instance.lock"))
        self._lock.setStaleLockTime(0)
        self._server_name = (
            f"WSLCommander-{sha256(str(location).casefold().encode()).hexdigest()[:24]}"
        )
        self._server: QLocalServer | None = None

    def start(self) -> InstanceOutcome:
        """Own the activation endpoint or hand the request to its owner."""
        if not self._lock.tryLock(0):
            if self._lock.error() != QLockFile.LockError.LockFailedError:
                raise InstanceStartupError("Could not acquire the application lock.")
            self._notify_running_instance()
            return InstanceOutcome.ACTIVATED
        QLocalServer.removeServer(self._server_name)
        self._server = QLocalServer(self)
        self._server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self._server.newConnection.connect(self._on_connection)
        if not self._server.listen(self._server_name):
            error = self._server.errorString()
            self.close()
            raise InstanceStartupError(
                f"Could not open the activation channel. {error}"
            )
        return InstanceOutcome.PRIMARY

    def _notify_running_instance(self) -> None:
        sock = QLocalSocket()
        deadline = time.monotonic() + 2
        while True:
            sock.connectToServer(self._server_name)
            if sock.waitForConnected(100):
                break
            sock.abort()
            if time.monotonic() >= deadline:
                raise InstanceStartupError(
                    "The running instance could not be reached. Try again shortly."
                )
            time.sleep(0.05)
        if sock.write(_ACTIVATE_MSG) != len(_ACTIVATE_MSG):
            raise InstanceStartupError("Could not send the activation request.")
        sock.flush()
        if not sock.bytesAvailable():
            sock.waitForReadyRead(2000)
        response = sock.readAll().data()
        sock.disconnectFromServer()
        if response == _REJECT:
            raise InstanceStartupError(
                "WSL Commander is starting or closing. Try again shortly."
            )
        if response != _ACK:
            raise InstanceStartupError(
                "The running instance did not confirm activation."
            )

    def close(self) -> None:
        if self._server is not None:
            self._server.close()
        self._lock.unlock()

    # ── Internal ─────────────────────────────────────────────────────────

    def _on_connection(self) -> None:
        if self._server is None:
            return
        while self._server.hasPendingConnections():
            conn = self._server.nextPendingConnection()
            conn.readyRead.connect(lambda socket=conn: self._read(socket))
            conn.disconnected.connect(conn.deleteLater)
            if conn.bytesAvailable():
                self._read(conn)

    def _read(self, conn: QLocalSocket) -> None:
        data = conn.readAll().data()
        if data:
            conn.write(_ACK if data == _ACTIVATE_MSG and self._activate() else _REJECT)
            conn.flush()
