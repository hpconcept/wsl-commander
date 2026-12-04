"""Run bounded CLI commands with cooperative interruption from Qt workers."""

import subprocess
import time
from tempfile import TemporaryFile

from PyQt6.QtCore import QThread


def run_capture(args: list[str], timeout: int) -> subprocess.CompletedProcess:
    worker = QThread.currentThread()
    if worker.isInterruptionRequested():
        raise InterruptedError("Command cancelled.")
    # A descendant holding inherited output handles cannot delay the reader.
    with (
        TemporaryFile() as stdout,
        TemporaryFile() as stderr,
        subprocess.Popen(
            args,
            stdout=stdout,
            stderr=stderr,
            creationflags=subprocess.CREATE_NO_WINDOW,
        ) as process,
    ):
        deadline = time.monotonic() + timeout
        try:
            while not worker.isInterruptionRequested():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise subprocess.TimeoutExpired(args, timeout)
                try:
                    code = process.wait(timeout=min(0.2, remaining))
                except subprocess.TimeoutExpired:
                    continue
                stdout.seek(0)
                stderr.seek(0)
                return subprocess.CompletedProcess(
                    args, code, stdout.read(), stderr.read()
                )
            raise InterruptedError("Command cancelled.")
        except (InterruptedError, subprocess.TimeoutExpired):
            process.kill()
            raise
