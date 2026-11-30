"""Background watcher that tracks live USB attach state.

Polls usbipd on a timer and turns the device snapshot into
high-level events the rest of the app cares about:

* a device became **Attached** (auto-attach fired, or it was attached by hand)
* a device **detached** (unplugged or released)
* a device was **plugged in** (newly appears in the list) and should appear
  at the top of the tray "recent devices" list with a fresh timestamp

The first successful poll only *primes* the state so that devices already
present when the app starts do not produce a flood of notifications, and are
remembered with an unknown connection time.

Polling reuses :class:`ListUsbWorker` so the heavy ``usbipd`` call always runs
off the GUI thread.  A failed poll does *not* stop the loop (a transient
``usbipd`` failure must not permanently kill the reconcile/tray feed); the
error is reported once per failure streak instead.
"""

from datetime import datetime

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from app.models.usb_device import UsbDevice, UsbSnapshot, UsbSnapshotSource
from app.services.tasks import TaskGroup
from app.utils.settings import SettingsStore, settings_store
from app.workers.usb_worker import ListUsbWorker

# How often to refresh attach state.  Long enough to be unobtrusive, short
# enough that attach/detach notifications feel immediate.
POLL_INTERVAL_MS = 6000


def is_attached(device: UsbDevice) -> bool:
    return device.state.strip().lower() == "attached"


class DeviceWatcher(QObject):
    """Emits attach/detach events by polling usbipd."""

    attached = pyqtSignal(str, str)  # key, description
    detached = pyqtSignal(str, str)  # key, description
    devicesUpdated = pyqtSignal(list)  # latest display rows, including fallback
    authoritativeDevicesUpdated = pyqtSignal(list)  # structured state only
    error = pyqtSignal(str)  # usbipd listing failed

    def __init__(
        self, tasks: TaskGroup, parent=None, *, store: SettingsStore = settings_store
    ):
        super().__init__(parent)
        self._tasks = tasks
        self._store = store
        self._collision_save_failed = False
        self._display: tuple[UsbDevice, ...] = ()
        self._last: dict[str, UsbDevice] = {}
        self._primed = False
        self._failing = False
        self._worker: ListUsbWorker | None = None
        self._poll_pending = False
        self._timer = QTimer(self)
        self._timer.setInterval(POLL_INTERVAL_MS)
        self._timer.timeout.connect(self._poll)

    # ── Control ──────────────────────────────────────────────────────────

    def start(self) -> None:
        if not self._timer.isActive():
            self._timer.start()
        # Kick an immediate first poll so the tray is fresh on open.
        self._poll()

    def stop(self) -> None:
        self._timer.stop()
        self._poll_pending = False

    # ── Queries (latest poll snapshot) ───────────────────────────────────

    def devices(self) -> list[UsbDevice]:
        """Latest poll snapshot (empty until the first poll completes)."""
        return list(self._display)

    def poll_now(self) -> None:
        """Request an immediate poll (e.g. right after a usbipd action)."""
        if self._worker is None:
            self._poll()
        else:
            self._poll_pending = True

    def is_device_attached(self, key: str) -> bool:
        return self._last.get(key) is not None and is_attached(self._last[key])

    # ── Polling ──────────────────────────────────────────────────────────

    def _poll(self) -> None:
        # Skip if a poll is still in flight (slow machine / hung usbipd).
        if not self._timer.isActive() or self._worker is not None:
            return
        worker = ListUsbWorker(parent=self)
        worker.result.connect(self._on_result)
        worker.error.connect(self._on_error)
        worker.finished.connect(self._on_finished)
        self._worker = worker
        self._tasks.start(worker, cancellable=True)

    def _on_finished(self) -> None:
        worker = self.sender()
        if worker is self._worker:
            self._worker = None
        if self._poll_pending:
            self._poll_pending = False
            self._poll()

    def _on_error(self, message: str) -> None:
        if not self._timer.isActive():
            return
        # Keep the timer running: the poll interval is itself the backoff, and
        # stopping it would permanently kill auto-attach reconciliation and
        # tray notifications for a transient usbipd failure.  Report the
        # failure once per streak so a persistently broken usbipd does not
        # spam the USB page.
        if not self._failing:
            self._failing = True
            self.error.emit(message)

    def _on_result(self, snapshot: UsbSnapshot) -> None:
        if not self._timer.isActive():
            return
        self._failing = False
        self._display = snapshot.devices
        if snapshot.source is UsbSnapshotSource.STATE:
            self._track_state(snapshot.devices)
            self.authoritativeDevicesUpdated.emit(list(snapshot.devices))
        self.devicesUpdated.emit(list(snapshot.devices))

    def _track_state(self, devices: tuple[UsbDevice, ...]) -> None:
        ambiguous = {
            device.ambiguous_hwid for device in devices if device.ambiguous_hwid
        }
        saved = self._store.observe_usb_collisions(ambiguous)
        if not saved and not self._collision_save_failed:
            self.error.emit(
                "Could not save USB identity history. Devices with duplicate identities are paused for this session."
            )
        self._collision_save_failed = not saved
        uncertain = [
            device
            for device in devices
            if device.ambiguous_hwid or device.hwid in self._store.data.collided_usb_ids
        ]
        uncertain_ports = {device.busid for device in uncertain}
        uncertain_keys = {device.ambiguous_hwid or device.hwid for device in uncertain}
        current = {
            device.key: device
            for device in devices
            if device.busid not in uncertain_ports
        }
        recents_changed = False

        for key, device in current.items():
            prev = self._last.get(key)
            now_attached = is_attached(device)
            was_attached = prev is not None and is_attached(prev)

            if now_attached and not was_attached and self._primed:
                self.attached.emit(key, device.description)
            elif was_attached and not now_attached and self._primed:
                self.detached.emit(key, device.description)

            # Recent list = *any* USB device, tracked by connection time and
            # keyed by stable identity: a device never seen before was just
            # plugged in (fresh timestamp), and a changed description on a
            # known identity means a different device took its port (re-plug).
            # Devices already present when the app started are remembered
            # with an unknown time.
            if prev is None:
                if self._primed:
                    stamp = datetime.now().isoformat(timespec="seconds")
                else:
                    existing = next(
                        (d for d in self._store.data.recent_devices if d.key == key),
                        None,
                    )
                    if existing is not None:
                        # Known from a previous session: keep its timestamp,
                        # refresh the name, current bus ID, and hwid.
                        changed = False
                        if (
                            device.description
                            and existing.description != device.description
                        ):
                            existing.description = device.description
                            changed = True
                        if existing.busid != device.busid:
                            existing.busid = device.busid
                            changed = True
                        if device.hwid and existing.hwid != device.hwid:
                            existing.hwid = device.hwid
                            changed = True
                        if changed:
                            recents_changed = True
                        continue
                    stamp = ""  # connected before we started watching
                if self._store.data.record_recent(
                    device.busid,
                    device.description,
                    last_seen=stamp,
                    hwid=device.hwid,
                ):
                    recents_changed = True
            elif prev.description != device.description:
                stamp = datetime.now().isoformat(timespec="seconds")
                if self._store.data.record_recent(
                    device.busid,
                    device.description,
                    last_seen=stamp,
                    hwid=device.hwid,
                ):
                    recents_changed = True
            elif prev.busid != device.busid:
                # Same identity, new port: keep the timestamp but refresh the
                # handle stored in the recent list.
                if self._store.data.update_recent_handle(
                    key, device.busid, device.hwid
                ):
                    recents_changed = True

        # Retain observations whose identity could not be resolved this time.
        # They did not enter the history/diff loop above as port-only rows.
        for key, previous in self._last.items():
            if key in uncertain_keys or previous.busid in uncertain_ports:
                current.setdefault(key, previous)

        # A device that was attached and vanished from the list entirely
        # (unplugged) counts as detached too.
        if self._primed:
            for key, prev in self._last.items():
                if key not in current and is_attached(prev):
                    self.detached.emit(key, prev.description)

        if recents_changed:
            self._store.save()

        self._last = current
        self._primed = True
