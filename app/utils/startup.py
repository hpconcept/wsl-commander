"""Register WSL Commander to start at Windows login.

The downloadable build uses the per-user ``HKCU\\...\\CurrentVersion\\Run`` key,
the standard, admin-free mechanism for launch-at-logon.  The MSIX (Microsoft
Store) build cannot use it, because Windows redirects its registry writes, so
it uses the startup task declared in the package manifest.  Both launch with
``--tray`` so the app starts minimized to the notification area and restores
persisted auto-attach sessions without user interaction.
"""

import os
import sys
import threading

from PyQt6.QtCore import QObject, pyqtSignal

from app.utils.packaging import is_packaged

_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_VALUE_NAME = "WSLCommander"

TRAY_FLAG = "--tray"
# Must match the TaskId in packaging/msix/AppxManifest.xml.
STARTUP_TASK_ID = "WSLCommanderStartup"


def _with_startup_task(action):
    """Run *action(task)* on the package's startup task and return its result.

    WinRT refuses to block on the Qt thread (a single-threaded apartment), so
    the call runs on a short-lived thread.
    """
    outcome = {}

    def run():
        try:
            from winrt.windows.applicationmodel import StartupTask

            task = StartupTask.get_async(STARTUP_TASK_ID).get()
            outcome["value"] = action(task)
        except (ImportError, OSError, RuntimeError) as exc:
            outcome["error"] = exc

    thread = threading.Thread(target=run)
    thread.start()
    thread.join()
    if "value" not in outcome:
        raise OSError(str(outcome.get("error", "Startup task is unavailable.")))
    return outcome["value"]


def _task_enabled(state) -> bool:
    return state.name in ("ENABLED", "ENABLED_BY_POLICY")


def _set_startup_task(enabled: bool) -> bool:
    def apply(task):
        if enabled:
            # Stays disabled if the user turned it off in Windows settings.
            return _task_enabled(task.request_enable_async().get())
        task.disable()
        return True

    try:
        return _with_startup_task(apply)
    except OSError:
        return False


def failure_message() -> str:
    """Explain why changing the start-at-login preference failed."""
    if is_packaged():
        return "Allow WSL Commander under Windows Settings > Apps > Startup."
    return "Could not modify the Windows Run registry key."


def _launch_command() -> str:
    """Build the command line used at logon.

    For a frozen (PyInstaller) build this is the exe path; when running from
    source it is ``pythonw.exe main.py`` so no console window pops up.
    ``pythonw`` lives next to ``python`` in every venv/installation.
    """
    if getattr(sys, "frozen", False):
        base = f'"{sys.executable}"'
    else:
        python_dir = os.path.dirname(sys.executable)
        pythonw = os.path.join(python_dir, "pythonw.exe")
        script = os.path.join(
            os.path.dirname(
                os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            ),
            "main.py",
        )
        if os.path.isfile(pythonw):
            base = f'"{pythonw}" "{script}"'
        else:
            base = f'"{sys.executable}" "{script}"'
    return f"{base} {TRAY_FLAG}"


def is_registered() -> bool:
    """Return *True* if the app is set to start at login."""
    if sys.platform != "win32":
        return False
    if is_packaged():
        try:
            return _with_startup_task(lambda task: _task_enabled(task.state))
        except OSError:
            return False
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as key:
            value, _ = winreg.QueryValueEx(key, _VALUE_NAME)
        return isinstance(value, str) and bool(value)
    except OSError:
        return False


def register() -> bool:
    """Enable start at login.  Returns success."""
    if sys.platform != "win32":
        return False
    if is_packaged():
        return _set_startup_task(True)
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, _RUN_KEY, 0, winreg.KEY_SET_VALUE
        ) as key:
            winreg.SetValueEx(key, _VALUE_NAME, 0, winreg.REG_SZ, _launch_command())
        return True
    except OSError:
        return False


def unregister() -> bool:
    """Disable start at login.  Returns success (True if it was off already)."""
    if sys.platform != "win32":
        return False
    if is_packaged():
        return _set_startup_task(False)
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, _RUN_KEY, 0, winreg.KEY_SET_VALUE
        ) as key:
            winreg.DeleteValue(key, _VALUE_NAME)
        return True
    except FileNotFoundError:
        return True
    except OSError:
        return False


class LoginPreference(QObject):
    changed = pyqtSignal(bool)

    def set_enabled(self, enabled: bool) -> bool:
        result = register() if enabled else unregister()
        self.changed.emit(is_registered())
        return result


login_preference = LoginPreference()
