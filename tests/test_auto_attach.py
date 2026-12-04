import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtCore import QObject, pyqtSignal

from app.models.usb_device import UsbDevice, UsbSnapshotSource
from app.services.auto_attach_manager import AutoAttachManager
from app.services.tasks import TaskGroup
from app.utils.settings import AutoAttachEntry, SettingsStore
from app.workers.usb_worker import (
    UsbAction,
    UsbCommand,
    UsbCommandWorker,
    list_usb_devices,
    parse_usbipd_state,
)


class FakeWorker(QObject):
    done = pyqtSignal(bool, str)
    finished = pyqtSignal()

    def __init__(self, command, *, parent):
        super().__init__(parent)
        self.command = command

    def start(self):
        pass

    def wait(self):
        return True


class AutoAttachTests(unittest.TestCase):
    key = "1234:5678:SERIAL"

    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.path = str(Path(directory) / "settings.json")
        self.store = SettingsStore(self.path)
        self.enterContext(
            patch("app.services.auto_attach_manager.UsbCommandWorker", FakeWorker)
        )
        self.tasks = TaskGroup()
        self.manager = AutoAttachManager(self.tasks, store=self.store)

    def device(self, port="1-2", identity=None):
        return UsbDevice(port, "USB device", "Shared", hwid=identity or self.key)

    def test_stop_then_quit_never_restores_rule(self):
        self.assertTrue(self.manager.start(self.key, "1-2", keep_alive=True))
        self.manager.reconcile([self.device()])
        worker = self.manager.findChild(FakeWorker)
        self.manager.stop(self.key)
        self.tasks.close()
        self.assertNotIn(self.key, SettingsStore(self.path).data.auto_attach)
        self.assertTrue(self.tasks.has_tasks())
        worker.finished.emit()
        self.assertFalse(self.tasks.has_tasks())

    def test_restore_uses_current_port_and_never_matches_previous_occupant(self):
        self.store.data.set_entry(
            AutoAttachEntry("1-2", hwid=self.key, keep_alive=True)
        )
        self.assertTrue(self.store.save())
        self.assertEqual(SettingsStore(self.path).data.entry(self.key).busid, "1-2")
        self.manager.reconcile([self.device(identity="1234:5678:OTHER")])
        self.assertFalse(self.tasks.has_tasks())
        self.manager.reconcile([self.device("3-4")])
        self.assertEqual(self.manager.findChild(FakeWorker).command.device.busid, "3-4")

    def test_no_overlapping_attempts_and_no_restart_after_quit(self):
        self.manager.start(self.key, "1-2", keep_alive=True)
        self.manager.reconcile([self.device()])
        worker = self.manager.findChild(FakeWorker)
        self.manager.reconcile([self.device("3-4")])
        self.assertEqual(self.manager.findChildren(FakeWorker), [worker])
        self.tasks.close()
        worker.finished.emit()
        self.manager.reconcile([self.device("3-4")])
        self.assertFalse(self.tasks.has_tasks())

    def test_legacy_port_rule_is_dormant_and_pid_is_ignored(self):
        Path(self.path).write_text(
            '{"auto_attach":{"1-2":{"keep_alive":true,"child_pid":42}}}',
            encoding="utf-8",
        )
        store = SettingsStore(self.path)
        manager = AutoAttachManager(self.tasks, store=store)
        manager.reconcile([self.device()])
        self.assertTrue(manager.has_rule("1-2"))
        self.assertFalse(self.tasks.has_tasks())
        self.assertTrue(store.save())
        self.assertNotIn("child_pid", Path(self.path).read_text(encoding="utf-8"))

    def test_save_failure_leaves_existing_rule_enabled(self):
        self.manager.start(self.key, "1-2", keep_alive=True)
        with patch.object(self.store, "save", return_value=False):
            self.manager.stop(self.key)
        self.assertTrue(self.manager.has_rule(self.key))

    def test_keep_after_restart_only_updates_confirmed_rules(self):
        self.assertFalse(self.manager.set_keep_alive(self.key, True))
        self.assertFalse(self.manager.has_rule(self.key))
        self.manager.start(self.key, "1-2", distro="Test Distro")
        with patch.object(self.store, "save", return_value=False):
            self.assertFalse(self.manager.set_keep_alive(self.key, True))
        self.assertFalse(self.manager.is_keep_alive(self.key))
        self.assertTrue(self.manager.set_keep_alive(self.key, True))
        self.assertEqual(
            SettingsStore(self.path).data.entry(self.key).distro, "Test Distro"
        )

    def test_degraded_snapshot_cannot_reattach_replacement(self):
        self.assertFalse(self.manager.start("1-2", "1-2"))
        self.assertTrue(self.manager.start(self.key, "1-2"))
        with patch(
            "app.workers.usb_worker._run",
            side_effect=[
                (-1, "", "Command timed out."),
                (
                    0,
                    "Connected:\nBUSID  VID:PID  DEVICE  STATE\n1-2  5678:abcd  Replacement  Shared",
                    "",
                ),
            ],
        ):
            snapshot, error = list_usb_devices()
        self.assertEqual(snapshot.source, UsbSnapshotSource.LIST)
        self.assertEqual(snapshot.devices[0].description, "Replacement")
        self.assertFalse(error)
        self.manager.reconcile(list(snapshot.devices))
        self.assertFalse(self.tasks.has_tasks())

    def test_manual_mutation_reserves_port_before_reconciliation(self):
        device = self.device()
        self.manager.start(self.key, "1-2", keep_alive=True)
        self.assertTrue(self.manager.submit(UsbCommand(UsbAction.ATTACH, device)))
        worker = self.manager.findChild(FakeWorker)
        self.manager.reconcile([device])
        self.assertEqual(self.manager.findChildren(FakeWorker), [worker])
        for action in (UsbAction.DETACH, UsbAction.UNBIND):
            self.assertFalse(self.manager.submit(UsbCommand(action, device)))
            self.assertTrue(self.manager.has_rule(self.key))
        worker.finished.emit()
        self.assertTrue(self.manager.submit(UsbCommand(UsbAction.DETACH, device)))
        self.assertTrue(self.manager.has_rule(self.key))
        detach = self.manager.findChildren(FakeWorker)[-1]
        detach.done.emit(True, "Detached")
        self.assertFalse(self.manager.has_rule(self.key))

    def test_failed_detach_preserves_rule(self):
        self.manager.start(self.key, "1-2", keep_alive=True)
        self.assertTrue(
            self.manager.submit(UsbCommand(UsbAction.DETACH, self.device()))
        )
        worker = self.manager.findChild(FakeWorker)
        worker.done.emit(False, "Port occupant changed")
        worker.finished.emit()
        self.assertTrue(self.manager.has_rule(self.key))

    def test_late_detach_cannot_remove_replacement_rule(self):
        self.manager.start(self.key, "1-2", distro="old", keep_alive=True)
        self.assertTrue(
            self.manager.submit(UsbCommand(UsbAction.DETACH, self.device()))
        )
        worker = self.manager.findChild(FakeWorker)
        self.assertTrue(self.manager.stop(self.key))
        self.assertTrue(
            self.manager.start(self.key, "1-2", distro="new", keep_alive=True)
        )
        worker.done.emit(True, "Detached")
        worker.finished.emit()
        self.assertEqual(SettingsStore(self.path).data.entry(self.key).distro, "new")

    def test_rule_removal_failure_during_quit_can_be_retried(self):
        self.manager.start(self.key, "1-2", keep_alive=True)
        self.assertTrue(
            self.manager.submit(UsbCommand(UsbAction.DETACH, self.device()))
        )
        worker = self.manager.findChild(FakeWorker)
        self.tasks.close()
        with patch.object(self.store, "save", return_value=False):
            worker.done.emit(True, "Detached")
            worker.finished.emit()
            self.assertTrue(self.manager.has_pending_rule_removals())
            self.manager.retry_pending_rule_removals()
            self.assertTrue(self.manager.has_pending_rule_removals())
        self.manager.retry_pending_rule_removals()
        self.assertFalse(self.manager.has_pending_rule_removals())
        self.assertIsNone(SettingsStore(self.path).data.entry(self.key))

    def test_port_only_detach_is_rejected_when_a_rule_could_reattach(self):
        self.manager.start(self.key, "3-4", keep_alive=True)
        fallback = UsbDevice("1-2", "Unknown identity", "Attached")
        self.assertFalse(self.manager.submit(UsbCommand(UsbAction.DETACH, fallback)))
        self.assertFalse(self.tasks.has_tasks())
        self.assertTrue(self.manager.has_rule(self.key))
        self.manager.stop(self.key)
        self.assertTrue(self.manager.submit(UsbCommand(UsbAction.DETACH, fallback)))

    def test_automatic_attempt_blocks_manual_mutation(self):
        device = self.device()
        self.manager.start(self.key, "1-2")
        self.manager.reconcile([device])
        self.assertFalse(self.manager.submit(UsbCommand(UsbAction.DETACH, device)))
        self.assertTrue(self.manager.has_rule(self.key))

    def test_known_duplicate_stays_paused_after_restart_until_port_is_confirmed(self):
        self.manager.start(self.key, "1-2", keep_alive=True)
        self.assertTrue(self.store.observe_usb_collisions({self.key}))
        self.manager.reconcile([self.device("1-3")])
        self.assertFalse(self.tasks.has_tasks())
        reloaded = SettingsStore(self.path)
        manager = AutoAttachManager(self.tasks, store=reloaded)
        manager.reconcile([self.device("1-3")])
        self.assertFalse(self.tasks.has_tasks())

        self.assertTrue(manager.stop(self.key))
        self.assertFalse(manager.start(self.key, "1-3", keep_alive=True))
        self.assertTrue(
            manager.start(self.key, "1-2", keep_alive=True, confirm_port=True)
        )
        self.assertEqual(
            SettingsStore(self.path).data.entry(self.key).pinned_busid, "1-2"
        )
        manager.reconcile([self.device("1-3")])
        self.assertFalse(self.tasks.has_tasks())
        manager.reconcile([self.device("1-2")])
        self.assertTrue(self.tasks.has_tasks())

    def test_unreadable_settings_cannot_be_overwritten_by_defaults(self):
        self.manager.start(self.key, "1-2", keep_alive=True)
        original = Path(self.path).read_bytes()
        with (
            patch("app.utils.settings.open", side_effect=PermissionError, create=True),
            self.assertRaises(PermissionError),
        ):
            self.store.open(self.path)
        self.assertFalse(self.store.set_close_to_tray(True))
        self.assertEqual(Path(self.path).read_bytes(), original)
        self.store.open(self.path)
        self.assertTrue(self.store.set_close_to_tray(True))
        self.assertIsNotNone(SettingsStore(self.path).data.entry(self.key))

    def test_detach_on_duplicate_port_preserves_rule_for_confirmed_port(self):
        self.assertTrue(self.store.observe_usb_collisions({self.key}))
        self.assertTrue(
            self.manager.start(self.key, "1-2", keep_alive=True, confirm_port=True)
        )
        self.assertTrue(
            self.manager.submit(UsbCommand(UsbAction.DETACH, self.device("1-3")))
        )
        worker = self.manager.findChild(FakeWorker)
        worker.done.emit(True, "Detached")
        worker.finished.emit()
        self.assertEqual(
            SettingsStore(self.path).data.entry(self.key).pinned_busid, "1-2"
        )


class UsbSnapshotTests(unittest.TestCase):
    def test_snapshot_uses_instance_identity_and_excludes_disconnected_binding(self):
        state = {
            "Devices": [
                {
                    "BusId": "1-2",
                    "InstanceId": r"USB\VID_1234&PID_5678\serial",
                    "PersistedGuid": "guid",
                },
                {"BusId": None, "PersistedGuid": "another-guid"},
            ]
        }
        devices = parse_usbipd_state(json.dumps(state))
        self.assertEqual(
            [(d.key, d.state) for d in devices], [("1234:5678:SERIAL", "Shared")]
        )

    def test_identical_models_without_serials_are_keyed_by_location(self):
        devices = parse_usbipd_state(
            json.dumps(
                {
                    "Devices": [
                        {
                            "BusId": "1-2",
                            "InstanceId": r"USB\VID_1234&PID_5678\6&306E0096&3&5",
                        },
                        {
                            "BusId": "1-3",
                            "InstanceId": r"USB\VID_1234&PID_5678\6&306E0096&3&6",
                        },
                    ]
                }
            )
        )
        self.assertTrue(all(device.key.startswith("port:") for device in devices))
        self.assertNotEqual(devices[0].key, devices[1].key)

    def test_invalid_snapshot_is_an_error(self):
        with self.assertRaises(ValueError):
            parse_usbipd_state('{"Devices": {}}')

    def test_attach_uses_one_shot_command_with_optional_distribution(self):
        device = UsbDevice("1-2", "USB device", "Shared")
        worker = UsbCommandWorker(UsbCommand(UsbAction.ATTACH, device, "Test Distro"))
        with patch("app.workers.usb_worker._run", return_value=(0, "", "")) as run:
            worker.run()
        run.assert_called_once_with(
            ["usbipd.exe", "attach", "--wsl", "Test Distro", "--busid", "1-2"]
        )

    def test_identity_is_rechecked_immediately_before_auto_attach(self):
        original = UsbDevice("1-2", "USB device", "Shared", hwid="1234:5678:OLD")
        replacement = UsbDevice("1-2", "USB device", "Shared", hwid="1234:5678:NEW")
        worker = UsbCommandWorker(
            UsbCommand(UsbAction.ATTACH, original, automatic=True)
        )
        with (
            patch(
                "app.workers.usb_worker.read_usb_state",
                return_value=([replacement], ""),
            ),
            patch("app.workers.usb_worker._run") as run,
        ):
            worker.run()
        run.assert_not_called()

    def test_only_explicit_verified_bind_or_unbind_can_request_elevation(self):
        device = UsbDevice("1-2", "USB", "Shared", hwid="1234:5678:SERIAL")
        for action in (UsbAction.BIND, UsbAction.UNBIND):
            with (
                self.subTest(action=action),
                patch(
                    "app.workers.usb_worker.read_usb_state", return_value=([device], "")
                ) as state,
                patch(
                    "app.workers.usb_worker.run_or_elevate", return_value=(0, "", "")
                ) as elevate,
            ):
                UsbCommandWorker(UsbCommand(action, device, automatic=True)).run()
                unknown = UsbDevice("1-2", "USB", "Shared")
                UsbCommandWorker(UsbCommand(action, unknown)).run()
                state.assert_not_called()
                elevate.assert_not_called()
                UsbCommandWorker(UsbCommand(action, device)).run()
                state.assert_called_once_with()
                elevate.assert_called_once_with(
                    ["usbipd.exe", action.value, "--busid", "1-2"]
                )
