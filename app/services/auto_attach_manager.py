"""Apply auto-attach rules using a fresh USB snapshot and one-shot commands."""

import time
from dataclasses import dataclass, replace

from PyQt6.QtCore import QObject, pyqtSignal

from app.models.usb_device import UsbDevice
from app.services.tasks import TaskGroup
from app.utils.settings import AutoAttachEntry, SettingsStore, settings_store
from app.workers.usb_worker import UsbAction, UsbCommand, UsbCommandWorker

RETRY_BACKOFF_S = 15.0


@dataclass(frozen=True)
class PendingCommand:
    worker: UsbCommandWorker
    # Edits replace the entry; refreshing its port leaves the revision intact.
    rule_at_admission: AutoAttachEntry | None


class AutoAttachManager(QObject):
    started = pyqtSignal(str)
    stopped = pyqtSignal(str)
    error = pyqtSignal(str, str)
    entryChanged = pyqtSignal(str)
    scanRequested = pyqtSignal()
    commandDone = pyqtSignal(bool, str)

    def __init__(
        self, tasks: TaskGroup, parent=None, *, store: SettingsStore = settings_store
    ):
        super().__init__(parent)
        self._store = store
        self._tasks = tasks
        self._commands: dict[str, PendingCommand] = {}
        self._retry_after: dict[str, float] = {}
        self._pending_rule_removals: set[str] = set()

    def has_pending_rule_removals(self) -> bool:
        return bool(self._pending_rule_removals)

    def retry_pending_rule_removals(self) -> None:
        for key in sorted(self._pending_rule_removals):
            self._remove_rule(key)

    def rule_keys(self) -> list[str]:
        return sorted(self._store.data.auto_attach)

    def has_rule(self, key: str) -> bool:
        return self._store.data.entry(key) is not None

    def is_keep_alive(self, key: str) -> bool:
        entry = self._store.data.entry(key)
        return bool(entry and entry.keep_alive)

    def has_identity_collision(self, key: str) -> bool:
        return key in self._store.data.collided_usb_ids

    def is_rule_paused_for_port(self, key: str, busid: str) -> bool:
        rule = self._store.data.entry(key)
        return rule is not None and not self._rule_matches_port(rule, busid)

    def _rule_matches_port(self, rule: AutoAttachEntry, busid: str) -> bool:
        if rule.pinned_busid:
            return rule.pinned_busid == busid
        return not self.has_identity_collision(rule.key)

    def start(
        self,
        key: str,
        busid: str,
        distro: str = "",
        description: str = "",
        keep_alive: bool = False,
        *,
        confirm_port: bool = False,
    ) -> bool:
        if self._tasks.closing or self.has_rule(key):
            return False
        if self.has_identity_collision(key) and not confirm_port:
            self.error.emit(
                key,
                "This USB identity was shared by multiple devices. Confirm a port in the USB page.",
            )
            return False
        entry = AutoAttachEntry(
            busid=busid,
            hwid=key if key != busid else "",
            distro=distro,
            description=description,
            keep_alive=keep_alive,
            pinned_busid=busid if confirm_port else "",
        )
        if not self._change_rule(key, entry):
            return False
        self.started.emit(key)
        self.scanRequested.emit()
        return True

    def stop(self, key: str) -> bool:
        if self._tasks.closing:
            return False
        return self._remove_rule(key)

    def _remove_rule(self, key: str) -> bool:
        if not self.has_rule(key):
            self._pending_rule_removals.discard(key)
            return True
        if self._change_rule(key, None):
            self._retry_after.pop(key, None)
            self.stopped.emit(key)
            return True
        return False

    def set_keep_alive(self, key: str, keep_alive: bool) -> bool:
        entry = self._store.data.entry(key)
        if self._tasks.closing or entry is None:
            return False
        return entry.keep_alive == keep_alive or self._change_rule(
            key, replace(entry, keep_alive=keep_alive)
        )

    @staticmethod
    def _has_identity(entry: AutoAttachEntry) -> bool:
        return bool(entry.hwid and not entry.hwid.startswith("vp:"))

    def _change_rule(self, key: str, entry: AutoAttachEntry | None) -> bool:
        if entry is not None and not self._has_identity(entry):
            self.error.emit(
                key, "Auto-attach needs a device identified by usbipd state."
            )
            return False
        rules = self._store.data.auto_attach
        previous = rules.pop(key, None)
        if entry is not None:
            rules[key] = entry
        if not self._store.save():
            rules.pop(key, None)
            if previous is not None:
                rules[key] = previous
            self.error.emit(key, "Could not save the auto-attach rule.")
            return False
        self._pending_rule_removals.discard(key)
        self.entryChanged.emit(key)
        return True

    def reconcile(self, devices: list[UsbDevice]) -> None:
        if self._tasks.closing:
            return
        by_key = {device.hwid: device for device in devices if device.hwid}
        now = time.monotonic()
        for key, rule in self._store.data.auto_attach.items():
            device = by_key.get(key)
            if device is None or device.state != "Shared":
                continue
            if not self._rule_matches_port(rule, device.busid):
                continue
            if key in self._pending_rule_removals or now < self._retry_after.get(
                key, 0
            ):
                continue
            if self.submit(
                UsbCommand(UsbAction.ATTACH, device, rule.distro, automatic=True)
            ):
                rule.busid = device.busid
                self._retry_after[key] = now + RETRY_BACKOFF_S

    def submit(self, command: UsbCommand) -> bool:
        device = command.device
        if self._tasks.closing:
            return False
        if (
            command.action.removes_rule
            and not device.hwid
            and self._store.data.auto_attach
        ):
            self.commandDone.emit(
                False,
                "Refresh USB devices before detaching or unbinding: "
                "a saved auto-attach rule could reconnect this device.",
            )
            return False
        if device.busid in self._commands or any(
            pending.worker.command.device.key == device.key
            for pending in self._commands.values()
        ):
            if not command.automatic:
                self.commandDone.emit(
                    False, "A USB command is already running for this device or port."
                )
            return False

        worker = UsbCommandWorker(command, parent=self)
        rule = self._store.data.entry(device.key)
        if rule is not None and not self._rule_matches_port(rule, device.busid):
            rule = None
        self._commands[device.busid] = PendingCommand(worker, rule)
        worker.done.connect(self._on_command_done)
        worker.finished.connect(self._on_command_finished)
        self._tasks.start(worker, f"USB {command.action.value} ({device.busid})")
        return True

    def _on_command_done(self, success: bool, message: str) -> None:
        command = self.sender().command
        key = command.device.key
        observed = self._commands[command.device.busid].rule_at_admission
        same_rule = observed is not None and self._store.data.entry(key) is observed
        if (
            success
            and command.action.removes_rule
            and same_rule
            and not self._remove_rule(key)
        ):
            # The USB command succeeded but the saved rule could not be removed.
            # Hold it for this run so polling does not undo the user's command.
            self._pending_rule_removals.add(key)
            success = False
            message += " Auto-attach is paused because its rule could not be removed. Use Stop Auto-Attach to retry."
        if self._tasks.closing:
            return
        if not command.automatic:
            self.commandDone.emit(success, message)
        elif not success and same_rule:
            self.error.emit(key, message)

    def _on_command_finished(self) -> None:
        del self._commands[self.sender().command.device.busid]
        if not self._tasks.closing:
            self.scanRequested.emit()
