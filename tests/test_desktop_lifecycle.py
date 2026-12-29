import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtCore import QEventLoop, QThread, QTimer
from PyQt6.QtWidgets import QApplication

from app.main_window import MainWindow
from app.models.usb_device import UsbDevice, UsbSnapshot, UsbSnapshotSource
from app.services.device_watcher import DeviceWatcher
from app.services.tasks import TaskGroup
from app.utils.settings import RecentDevice, Settings, SettingsStore, settings_store
from app.utils.single_instance import (
    InstanceOutcome,
    InstanceStartupError,
    SingleInstanceGuard,
)
from app.utils.subprocess_runner import run_capture
from app.workers.usb_worker import parse_usbipd_state


def wait_for_event(predicate, timeout_ms=4000):
    loop = QEventLoop()
    poll = QTimer()
    poll.timeout.connect(lambda: loop.quit() if predicate() else None)
    poll.start(10)
    limit = QTimer()
    limit.setSingleShot(True)
    limit.timeout.connect(loop.quit)
    limit.start(timeout_ms)
    loop.exec()
    return predicate()


class DesktopLifecycleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def make_window(self):
        for method in (
            "app.services.device_watcher.DeviceWatcher.start",
            "app.pages.distros_page.DistrosPage.refresh",
            "app.pages.usb_page.UsbPage.refresh",
            "app.pages.install_page.InstallPage._load_available",
        ):
            self.enterContext(patch(method))
        return MainWindow()

    def test_window_first_opened_from_tray_gets_its_start_size(self):
        window = self.make_window()
        window.hide()
        window._needs_initial_geometry = True
        window.resize(500, 500)
        window.show_and_raise()
        self.assertEqual((window.width(), window.height()), (1100, 720))

        # Later openings keep whatever size the user chose.
        window.resize(1000, 700)
        window.hide()
        window.show_and_raise()
        self.assertEqual((window.width(), window.height()), (1000, 700))
        window.hide()

    def test_missing_wslc_note_recommends_stable_wsl_update(self):
        with patch(
            "app.pages.distros_page.is_container_support_available",
            return_value=False,
        ):
            window = self.make_window()
        note = window.distros_page._support_note.text()
        self.assertIn("WSL 2.9.3+", note)
        self.assertIn("wslc.exe", note)
        self.assertIn("wsl --update", note)
        self.assertNotIn("--pre-release", note)
        with patch("app.main_window.QApplication.quit"):
            window.close()

    def test_quit_displays_pending_operation_and_waits_for_completion(self):
        window = self.make_window()

        class ExportWorker(QThread):
            def run(self):
                self.msleep(100)

        worker = ExportWorker()
        window._tasks.start(worker, "Export distribution")
        with patch("app.main_window.QApplication.quit") as quit_app:
            window.quit_application()
            progress = window._shutdown_progress
            self.assertTrue(progress.isVisible())
            self.assertIn("Export distribution", progress.labelText())
            self.assertFalse(window.show_and_raise())
            self.assertTrue(wait_for_event(lambda: quit_app.called))
            self.assertFalse(progress.isVisible())
        window.close()

    def test_shutdown_retries_unsaved_rule_removal_before_quitting(self):
        window = self.make_window()
        manager = window.auto_attach_manager
        with (
            patch.object(
                manager, "has_pending_rule_removals", side_effect=[True, True, False]
            ),
            patch.object(manager, "retry_pending_rule_removals") as retry,
            patch.object(
                window, "_confirm_retry_auto_attach_save", return_value=True
            ) as confirm,
            patch("app.main_window.QApplication.quit") as quit_app,
        ):
            window.quit_application()
            self.assertEqual(confirm.call_count, 2)
            self.assertEqual(retry.call_count, 2)
            self.assertTrue(wait_for_event(lambda: quit_app.called))
        window.close()

    def test_shutdown_retries_unsaved_collision_history(self):
        window = self.make_window()
        with (
            patch.object(settings_store, "_data", Settings()),
            patch.object(settings_store, "_collisions_dirty", False),
            patch.object(settings_store, "save", return_value=False),
            patch.object(
                window, "_confirm_retry_auto_attach_save", return_value=True
            ) as confirm,
            patch("app.main_window.QApplication.quit") as quit_app,
        ):
            self.assertFalse(settings_store.observe_usb_collisions({"1234:5678:DUP"}))

            def flush():
                settings_store._collisions_dirty = False
                return True

            with patch.object(
                settings_store, "flush_usb_collisions", side_effect=flush
            ) as retry:
                window.quit_application()
                confirm.assert_called_once()
                retry.assert_called_once()
                self.assertTrue(wait_for_event(lambda: quit_app.called))
        window.close()

    @unittest.skipUnless(sys.platform == "win32", "Windows subprocess runner")
    def test_quit_cancels_a_background_command_before_its_timeout(self):
        window = self.make_window()
        outcomes = []

        class ReadWorker(QThread):
            def run(self):
                try:
                    run_capture(
                        [sys.executable, "-c", "import time; time.sleep(10)"], 10
                    )
                except InterruptedError:
                    outcomes.append("cancelled")

        window._tasks.start(ReadWorker(), cancellable=True)
        with patch("app.main_window.QApplication.quit") as quit_app:
            QTimer.singleShot(250, window.quit_application)
            self.assertTrue(wait_for_event(lambda: quit_app.called))
        self.assertEqual(outcomes, ["cancelled"])
        window.close()

    def test_tray_rebuild_uses_stable_native_submenu_ownership(self):
        window = self.make_window()
        device = RecentDevice("1-2", "A & B", hwid="1234:5678:SERIAL")
        with patch.object(settings_store, "_data", Settings(recent_devices=[device])):
            tray = window.tray
            for _ in range(5):
                tray._rebuild_menu()
                recent = [action for action in tray._menu.actions() if action.menu()]
                self.assertEqual(
                    [action.menu() for action in recent], [tray._recent_menu]
                )
                self.assertEqual(len(tray._recent_menu.actions()), 3)
        window.deleteLater()

    def test_fallback_updates_display_without_changing_history_or_auto_attach(self):
        watcher = DeviceWatcher(TaskGroup())
        watcher._timer.start()
        self.addCleanup(watcher.stop)
        transitions = []
        displayed = []
        reconciled = []
        watcher.attached.connect(lambda *event: transitions.append(event))
        watcher.detached.connect(lambda *event: transitions.append(event))
        watcher.devicesUpdated.connect(displayed.append)
        watcher.authoritativeDevicesUpdated.connect(reconciled.append)
        known = UsbDevice("1-2", "USB", "Attached", hwid="1234:5678:SERIAL")
        fallback = UsbDevice("1-2", "USB", "Attached")
        with (
            patch.object(settings_store, "_data", Settings()),
            patch.object(settings_store, "save", return_value=True) as save,
        ):
            watcher._on_result(UsbSnapshot((known,), UsbSnapshotSource.STATE))
            watcher._on_result(UsbSnapshot((fallback,), UsbSnapshotSource.LIST))
            self.assertEqual(watcher.devices(), [fallback])
            self.assertTrue(watcher.is_device_attached(known.key))
            watcher._on_result(UsbSnapshot((known,), UsbSnapshotSource.STATE))
            self.assertEqual(transitions, [])
            self.assertEqual(displayed, [[known], [fallback], [known]])
            self.assertEqual(reconciled, [[known], [known]])
            self.assertEqual(
                [entry.key for entry in settings_store.data.recent_devices], [known.key]
            )
            save.assert_called_once()

    def test_ambiguous_rows_do_not_erase_a_verified_attachment(self):
        temporary = self.enterContext(tempfile.TemporaryDirectory())
        store = SettingsStore(str(Path(temporary) / "settings.json"))
        watcher = DeviceWatcher(TaskGroup(), store=store)
        watcher._timer.start()
        self.addCleanup(watcher.stop)
        transitions = []
        watcher.attached.connect(lambda key, _: transitions.append(("attach", key)))
        watcher.detached.connect(lambda key, _: transitions.append(("detach", key)))

        def snap(*ports):
            rows = [
                {
                    "BusId": port,
                    "Description": "USB",
                    "InstanceId": r"USB\VID_1234&PID_5678\SAME",
                    "ClientIPAddress": "172.16.0.1",
                }
                for port in ports
            ]
            return UsbSnapshot(
                tuple(parse_usbipd_state(json.dumps({"Devices": rows}))),
                UsbSnapshotSource.STATE,
            )

        verified = snap("1-2")
        key = verified.devices[0].key
        watcher._on_result(verified)
        watcher._on_result(snap("1-2", "1-3"))
        self.assertIn(key, store.data.collided_usb_ids)
        self.assertTrue(watcher.is_device_attached(key))
        self.assertEqual([row.hwid for row in watcher.devices()], ["", ""])
        watcher._on_result(verified)
        self.assertEqual(transitions, [])
        self.assertEqual([entry.key for entry in store.data.recent_devices], [key])
        watcher._on_result(snap())
        self.assertEqual(transitions, [("detach", key)])

    def test_invalid_appdata_is_reported_by_startup_instead_of_import(self):
        with tempfile.TemporaryDirectory() as directory:
            blocked = Path(directory) / "file"
            blocked.touch()
            child = (
                "import main; from unittest.mock import patch; "
                "mock = patch.object(main.QMessageBox, 'warning').start(); "
                "assert main.main() == 1; "
                "assert 'settings directory' in mock.call_args.args[2]"
            )
            result = subprocess.run(
                [sys.executable, "-B", "-c", child],
                env=dict(os.environ, APPDATA=str(blocked)),
                capture_output=True,
                text=True,
                timeout=8,
                check=False,
            )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_keep_after_restart_is_draft_until_start_and_reverts_on_failure(self):
        window = self.make_window()
        usb = window.usb_page
        device = UsbDevice("1-2", "USB device", "Shared", hwid="1234:5678:SERIAL")
        with (
            patch.object(settings_store, "_data", Settings()),
            patch.object(settings_store, "save", return_value=True) as save,
        ):
            usb._distro_combo.addItem("Demo distro")
            usb._distro_combo.setCurrentIndex(0)
            usb._on_usb_loaded([device])
            usb._table.selectRow(0)
            usb._keep_alive_check.setChecked(True)
            save.assert_not_called()
            self.assertFalse(window.auto_attach_manager.has_rule(device.key))
            usb._toggle_auto_attach()
            self.assertEqual(
                settings_store.data.entry(device.key).distro, "Demo distro"
            )
            self.assertTrue(settings_store.data.entry(device.key).keep_alive)
            save.return_value = False
            usb._keep_alive_check.setChecked(False)
            self.assertTrue(usb._keep_alive_check.isChecked())
        window.deleteLater()

    def test_activation_requires_acceptance_from_running_instance(self):
        with tempfile.TemporaryDirectory() as directory:
            env = dict(os.environ, APPDATA=directory)
            with patch.dict(os.environ, {"APPDATA": directory}):
                accepts = True
                primary = SingleInstanceGuard(lambda: accepts)
                self.assertIs(primary.start(), InstanceOutcome.PRIMARY)
            self.addCleanup(primary.close)
            child = (
                "from PyQt6.QtCore import QCoreApplication; "
                "from app.utils.single_instance import SingleInstanceGuard; "
                "app = QCoreApplication([]); "
                "print(SingleInstanceGuard(lambda: False).start().name)"
            )
            try:
                for accepts in (True, False):
                    with subprocess.Popen(
                        [sys.executable, "-B", "-c", child],
                        env=env,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                    ) as process:
                        if not wait_for_event(lambda: process.poll() is not None):
                            process.kill()
                            self.fail(
                                "Secondary process waited too long for activation."
                            )
                        stdout, stderr = process.communicate()
                    if accepts:
                        self.assertEqual(process.returncode, 0, stderr)
                        self.assertIn(b"ACTIVATED", stdout)
                    else:
                        self.assertNotEqual(process.returncode, 0)
                        self.assertIn(b"starting or closing", stderr)
            finally:
                primary.close()

    def test_listener_failure_reports_error_and_releases_lock(self):
        with (
            tempfile.TemporaryDirectory() as directory,
            patch("app.utils.single_instance.settings_dir", return_value=directory),
        ):
            primary = SingleInstanceGuard(lambda: True)
            with (
                patch(
                    "app.utils.single_instance.QLocalServer.listen", return_value=False
                ),
                self.assertRaisesRegex(InstanceStartupError, "activation channel"),
            ):
                primary.start()
            retry = SingleInstanceGuard(lambda: True)
            try:
                self.assertIs(retry.start(), InstanceOutcome.PRIMARY)
            finally:
                retry.close()
