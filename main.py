import os
import sys

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QApplication, QMessageBox
from qfluentwidgets import Theme, setTheme

from app.main_window import MainWindow
from app.utils.packaging import is_packaged
from app.utils.settings import SETTINGS_FILE_NAME, settings_dir, settings_store
from app.utils.single_instance import (
    InstanceOutcome,
    InstanceStartupError,
    SingleInstanceGuard,
)
from app.utils.startup import TRAY_FLAG
from app.utils.theme import apply_accent_color
from app.utils.wslc_locator import ensure_wslc_on_process_path


def main():
    # Make the WSL container CLI (wslc.exe) resolvable for this process only,
    # without modifying the user's persistent/system PATH.
    ensure_wslc_on_process_path()

    # Set an explicit AppUserModelID so Windows groups the app under its own
    # taskbar entry and uses our window icon instead of the generic python.exe
    # icon when running from source. Harmless on non-Windows platforms.
    # A packaged app gets its ID from the manifest, which must not be replaced.
    if sys.platform == "win32" and not is_packaged():
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "hpconcept.WSLCommander"
            )
        except Exception:
            pass

    # Enable High-DPI support
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )

    app = QApplication(sys.argv)
    app.setApplicationName("WSL Commander")
    app.setApplicationDisplayName("WSL Commander")
    app.setQuitOnLastWindowClosed(False)  # tray-resident app

    # Set application icon – prefer .ico (multi-resolution) over .png
    icon_path = os.path.join(os.path.dirname(__file__), "assets", "icon", "icon.ico")
    if not os.path.exists(icon_path):
        icon_path = os.path.join(
            os.path.dirname(__file__), "assets", "icon", "icon.png"
        )
    if os.path.exists(icon_path):
        app.setWindowIcon(QIcon(icon_path))

    setTheme(Theme.AUTO)
    apply_accent_color()

    try:
        directory = settings_dir()
    except OSError as exc:
        QMessageBox.warning(
            None,
            "WSL Commander",
            f"Could not open the application settings directory.\n\n{exc}",
        )
        return 1

    window = None
    guard = SingleInstanceGuard(
        lambda: window is not None and window.show_and_raise(),
        directory=directory,
    )
    try:
        if guard.start() is InstanceOutcome.ACTIVATED:
            return 0
        path = os.path.join(directory, SETTINGS_FILE_NAME)
        try:
            settings_store.open(path)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(
                None,
                "WSL Commander",
                f"Could not read the settings file. It was left in place.\n\n{path}\n\n{exc}",
            )
            return 1
        window = MainWindow(start_hidden=TRAY_FLAG in sys.argv[1:])
        if os.path.exists(icon_path):
            window.setWindowIcon(QIcon(icon_path))
        return app.exec()
    except InstanceStartupError as exc:
        QMessageBox.warning(None, "WSL Commander", str(exc))
        return 1
    finally:
        guard.close()


if __name__ == "__main__":
    sys.exit(main())
