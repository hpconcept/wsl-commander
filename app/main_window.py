from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QApplication, QMessageBox, QProgressDialog
from qfluentwidgets import FluentIcon, FluentWindow

from app.pages.container_create_page import ContainerCreatePage
from app.pages.distros_page import DistrosPage
from app.pages.install_page import InstallPage
from app.pages.settings_page import SettingsPage
from app.pages.usb_page import UsbPage
from app.services.auto_attach_manager import AutoAttachManager
from app.services.device_watcher import DeviceWatcher
from app.services.tasks import TaskGroup
from app.services.tray_service import TrayService
from app.utils.settings import settings_store


class MainWindow(FluentWindow):
    def __init__(self, start_hidden: bool = False):
        super().__init__()
        self._tasks = TaskGroup(self)
        self._tasks.changed.connect(self._update_shutdown_progress)
        self._tasks.drained.connect(self._finish_shutdown)
        self._shutdown_progress: QProgressDialog | None = None
        self._allow_close = False
        self._needs_initial_geometry = True
        self._init_window()
        self._init_services()
        self._init_navigation()
        if start_hidden and self.tray.is_available():
            self.tray.notify(
                "WSL Commander is running",
                "The app stays in the notification area. "
                "Double-click the icon to open it.",
                once_per_session=True,
            )
        else:
            self.show()

    def _init_window(self):
        self.setWindowTitle("WSL Commander")
        self.setMinimumSize(900, 650)
        self._apply_initial_geometry()

    def _apply_initial_geometry(self):
        self.resize(1100, 720)

        # Centre on the screen that contains the cursor (handles multi-monitor)
        screen = QApplication.screenAt(QApplication.screens()[0].geometry().center())
        if screen is None:
            screen = QApplication.primaryScreen()
        geo = screen.availableGeometry()
        self.move(
            geo.center().x() - self.width() // 2,
            geo.center().y() - self.height() // 2,
        )

    def _init_services(self):
        """Create app-level services (auto-attach manager + tray icon)."""
        self.auto_attach_manager = AutoAttachManager(self._tasks, self)
        self.device_watcher = DeviceWatcher(self._tasks, self)
        self.tray = TrayService(self.auto_attach_manager, self.device_watcher, self)
        self.tray.openRequested.connect(self.show_and_raise)
        self.tray.quitRequested.connect(self.quit_application)

        # Live attach/detach tracking for tray notifications + recent devices.
        # Each fresh device snapshot also reconciles the auto-attach desired
        # state, so a device plugged in later is attached automatically.
        self.device_watcher.authoritativeDevicesUpdated.connect(
            self.auto_attach_manager.reconcile
        )
        self.auto_attach_manager.scanRequested.connect(self.device_watcher.poll_now)
        self.device_watcher.start()

    def _init_navigation(self):
        self.distros_page = DistrosPage(self, tasks=self._tasks)
        self.usb_page = UsbPage(
            self.auto_attach_manager, self.device_watcher, self, tasks=self._tasks
        )
        self.install_page = InstallPage(self, tasks=self._tasks)
        self.container_create_page = ContainerCreatePage(self, tasks=self._tasks)

        self.addSubInterface(
            interface=self.distros_page,
            icon=FluentIcon.HOME,
            text="Distributions",
        )
        self.addSubInterface(
            interface=self.usb_page,
            icon=FluentIcon.CONNECT,
            text="USB Sharing",
        )
        self.addSubInterface(
            interface=self.install_page,
            icon=FluentIcon.DOWNLOAD,
            text="Install",
        )
        self.addSubInterface(
            interface=self.container_create_page,
            icon=FluentIcon.APPLICATION,
            text="Create Container",
        )
        self.settings_page = SettingsPage(self)
        self.addSubInterface(
            interface=self.settings_page,
            icon=FluentIcon.SETTING,
            text="Settings",
        )

        # Auto-refresh distributions page after an install/import completes
        self.install_page.distro_installed.connect(self.distros_page.refresh)
        self.distros_page.create_container_requested.connect(
            lambda: self.switchTo(self.container_create_page)
        )
        self.container_create_page.container_created.connect(self._on_container_created)
        # Catalogue install launches an external terminal – start polling until
        # the new distro appears
        self.install_page.install_launched.connect(
            self.distros_page.start_install_polling
        )

        self.navigationInterface.setCurrentItem(self.distros_page.objectName())

    def _on_container_created(self):
        self.distros_page.refresh()
        if self.distros_page._container_support:
            self.distros_page._filter_bar.setCurrentItem("containers")
        self.switchTo(self.distros_page)

    # ── Window lifecycle ─────────────────────────────────────────────────

    def show_and_raise(self) -> bool:
        """Restore from tray click or single-instance activation."""
        if self._tasks.closing:
            if self._shutdown_progress is not None:
                self._shutdown_progress.show()
                self._shutdown_progress.raise_()
                self._shutdown_progress.activateWindow()
            return False
        if self.isMinimized():
            self.showNormal()
        else:
            self.show()
        self.activateWindow()
        self.raise_()
        return True

    def quit_application(self):
        """Stop polling and drain in-flight commands before closing Qt."""
        if self._tasks.closing:
            return
        self.setEnabled(False)
        self.distros_page.stop_polling()
        self.device_watcher.stop()
        self._tasks.close()

    def _update_shutdown_progress(self) -> None:
        if not self._tasks.has_tasks():
            return
        if self._shutdown_progress is None:
            dialog = QProgressDialog()
            dialog.setWindowTitle("Closing WSL Commander")
            dialog.setWindowFlag(Qt.WindowType.WindowCloseButtonHint, False)
            dialog.setCancelButton(None)
            dialog.setRange(0, 0)
            self._shutdown_progress = dialog
        labels = self._tasks.labels()
        message = (
            "Waiting for:\n" + "\n".join(labels)
            if labels
            else "Stopping background refreshes…"
        )
        self._shutdown_progress.setLabelText(message)
        self._shutdown_progress.show()

    def _finish_shutdown(self) -> None:
        if self._shutdown_progress is not None:
            self._shutdown_progress.close()
            self._shutdown_progress = None
        while (
            self.auto_attach_manager.has_pending_rule_removals()
            or settings_store.has_unsaved_usb_collisions
        ):
            if not self._confirm_retry_auto_attach_save():
                break
            self.auto_attach_manager.retry_pending_rule_removals()
            settings_store.flush_usb_collisions()
        self.tray.hide()
        self._allow_close = True
        QTimer.singleShot(0, QApplication.quit)

    def _confirm_retry_auto_attach_save(self) -> bool:
        warning = QMessageBox()
        warning.setIcon(QMessageBox.Icon.Warning)
        warning.setWindowTitle("Closing WSL Commander")
        warning.setText("Could not save an auto-attach change.")
        warning.setInformativeText(
            "An existing rule may reconnect a USB device based on the last "
            "saved settings when WSL Commander starts again."
        )
        retry = warning.addButton(QMessageBox.StandardButton.Retry)
        leave = warning.addButton("Quit Anyway", QMessageBox.ButtonRole.DestructiveRole)
        warning.setDefaultButton(retry)
        warning.setEscapeButton(retry)
        warning.setWindowFlag(Qt.WindowType.WindowCloseButtonHint, False)
        warning.exec()
        return warning.clickedButton() is not leave

    def showEvent(self, event):
        # A window started hidden in the tray loses the size set at start-up and
        # falls back to the frameless base's 500x500, so set it again.
        if self._needs_initial_geometry:
            self._needs_initial_geometry = False
            self._apply_initial_geometry()
        super().showEvent(event)

    def closeEvent(self, event):
        """Close to tray when enabled; otherwise perform a real quit."""
        if self._allow_close:
            super().closeEvent(event)
            return
        event.ignore()
        if self._tasks.closing:
            return
        if settings_store.data.close_to_tray and self.tray.is_available():
            self.hide()
            self.tray.notify(
                "Still running",
                "WSL Commander was minimized to the notification area. "
                "Use the tray icon's Quit to exit.",
                once_per_session=True,
            )
            return
        # Tray disabled: closing the window quits the app.
        self.quit_application()
