"""Persistent application settings stored as JSON.

The file lives in ``%APPDATA%\\WSLCommander\\settings.json`` (per-user, no
admin rights needed, survives app upgrades).  Writes are atomic — content is
written to a temporary file in the same directory and then moved over the
target with ``os.replace`` — so a crash mid-write can never leave a
half-written settings file behind.

A missing file starts with defaults. An unreadable or malformed file is kept
intact so a later save cannot replace settings that failed to load.
"""

import contextlib
import dataclasses
import json
import os
import tempfile
from datetime import datetime

from PyQt6.QtCore import QObject, pyqtSignal

APP_DIR_NAME = "WSLCommander"
SETTINGS_FILE_NAME = "settings.json"


def settings_dir() -> str:
    """Return (and create) the per-user settings directory."""
    base = os.environ.get("APPDATA")
    if not base:
        base = os.path.join(os.path.expanduser("~"), ".config")
    path = os.path.join(base, APP_DIR_NAME)
    os.makedirs(path, exist_ok=True)
    return path


@dataclasses.dataclass
class AutoAttachEntry:
    """A persisted auto-attach request.

    Entries are keyed by their stable identity: ``hwid`` when known, else the
    (ephemeral) ``busid``.  ``busid`` is refreshed from each device snapshot
    and is only ever the handle passed to usbipd, so an entry survives the
    device re-enumerating on a different port.

    Keep-alive rules are restored when the application starts.
    """

    busid: str
    distro: str = ""
    keep_alive: bool = False
    description: str = ""
    hwid: str = ""
    pinned_busid: str = ""

    @property
    def key(self) -> str:
        return self.hwid or self.busid

    def to_dict(self) -> dict:
        return dataclasses.asdict(self)


@dataclasses.dataclass
class RecentDevice:
    """A device that was recently connected (tray quick-attach list)."""

    busid: str
    description: str = ""
    last_seen: str = ""  # ISO timestamp of the last connection event
    hwid: str = ""

    @property
    def key(self) -> str:
        return self.hwid or self.busid

    def to_dict(self) -> dict:
        return dataclasses.asdict(self)


MAX_RECENT_DEVICES = 4


@dataclasses.dataclass
class Notifications:
    """Which tray balloon notifications the user wants to receive."""

    started: bool = True  # an auto-attach session was started
    stopped: bool = True  # an auto-attach session was stopped
    error: bool = True  # an auto-attach attempt failed
    attached: bool = True  # a device became attached to WSL
    detached: bool = True  # a device detached from WSL


@dataclasses.dataclass
class Settings:
    close_to_tray: bool = False
    auto_attach: dict[str, AutoAttachEntry] = dataclasses.field(default_factory=dict)
    recent_devices: list[RecentDevice] = dataclasses.field(default_factory=list)
    notifications: Notifications = dataclasses.field(default_factory=Notifications)
    collided_usb_ids: set[str] = dataclasses.field(default_factory=set)

    def entry(self, key: str) -> AutoAttachEntry | None:
        return self.auto_attach.get(key)

    def set_entry(self, entry: AutoAttachEntry) -> None:
        self.auto_attach[entry.key] = entry

    def remove_entry(self, key: str) -> None:
        self.auto_attach.pop(key, None)

    def display(self, key: str) -> str:
        """Human-friendly label for a device *key* (its bus ID, not raw hwid).

        Falls back to the key itself when no current handle is known.  Shared
        by the tray and the USB page so both show the same handle for a device.
        """
        entry = self.entry(key)
        if entry is not None and entry.busid:
            return entry.busid
        for device in self.recent_devices:
            if device.key == key:
                return device.busid
        return key

    def update_recent_handle(self, key: str, busid: str, hwid: str = "") -> bool:
        """Refresh the stored bus ID of recent entry *key* without touching
        its timestamp or order.  Returns True if anything changed."""
        for device in self.recent_devices:
            if device.key == key:
                changed = False
                if device.busid != busid:
                    device.busid = busid
                    changed = True
                if hwid and device.hwid != hwid:
                    device.hwid = hwid
                    changed = True
                return changed
        return False

    def record_recent(
        self,
        busid: str,
        description: str,
        last_seen: str | None = None,
        hwid: str = "",
    ) -> bool:
        """Mark a device as most-recently connected. Returns True if changed.

        *last_seen* overrides the connection timestamp (``""`` = connected
        before the app started watching, so the time is unknown).  Devices are
        matched by stable identity (hwid when known, else busid), so the same
        device re-enumerated on a new port updates its entry instead of
        creating a duplicate.
        """
        key = hwid or busid
        now = (
            datetime.now().isoformat(timespec="seconds")
            if last_seen is None
            else last_seen
        )
        for device in self.recent_devices:
            if device.key == key:
                changed = (
                    device.description != description
                    or device.last_seen != now
                    or device.busid != busid
                )
                device.description = description or device.description
                device.last_seen = now
                device.busid = busid
                if hwid:
                    device.hwid = hwid
                self.recent_devices.remove(device)
                self.recent_devices.insert(0, device)
                self.recent_devices = self.recent_devices[:MAX_RECENT_DEVICES]
                return changed
        self.recent_devices.insert(
            0,
            RecentDevice(
                busid=busid, description=description, last_seen=now, hwid=hwid
            ),
        )
        self.recent_devices = self.recent_devices[:MAX_RECENT_DEVICES]
        return True


class SettingsStore(QObject):
    """Loads/saves :class:`Settings` and notifies listeners on change."""

    changed = pyqtSignal()

    def __init__(self, path: str | None = None):
        super().__init__()
        self._path: str | None = None
        self._data = Settings()
        self._collisions_dirty = False
        if path is not None:
            self.open(path)

    def open(self, path: str) -> None:
        self._path = None
        self._data = self._load(path)
        self._collisions_dirty = False
        self._path = path

    @property
    def data(self) -> Settings:
        return self._data

    # ── Persistence ──────────────────────────────────────────────────────

    def _load(self, path: str) -> Settings:
        try:
            with open(path, encoding="utf-8") as f:
                raw = json.load(f)
        except FileNotFoundError:
            return Settings()
        if not isinstance(raw, dict):
            raise ValueError("Expected a JSON object in the settings file.")

        settings = Settings(close_to_tray=bool(raw.get("close_to_tray", False)))
        collided = raw.get("collided_usb_ids", [])
        if not isinstance(collided, list) or any(
            not isinstance(key, str) for key in collided
        ):
            raise ValueError("Invalid USB identity history in the settings file.")
        settings.collided_usb_ids.update(collided)
        entries = raw.get("auto_attach")
        if isinstance(entries, dict):
            for busid, value in entries.items():
                if not isinstance(value, dict):
                    continue
                known = {f.name for f in dataclasses.fields(AutoAttachEntry)}
                kwargs = {k: v for k, v in value.items() if k in known}
                kwargs["busid"] = str(kwargs.get("busid", busid))
                # Coerce scalar fields so a hand-edited file cannot crash
                # later consumers with TypeError.
                for field in ("distro", "description", "hwid"):
                    if field in kwargs:
                        kwargs[field] = str(kwargs[field])
                if "pinned_busid" in kwargs and not isinstance(
                    kwargs["pinned_busid"], str
                ):
                    raise ValueError("Invalid USB port in a saved auto-attach rule.")
                kwargs["keep_alive"] = kwargs.get("keep_alive") is True
                try:
                    entry = AutoAttachEntry(**kwargs)
                except (TypeError, ValueError):
                    continue
                if entry.keep_alive:
                    settings.set_entry(entry)
        recents = raw.get("recent_devices")
        if isinstance(recents, list):
            known = {f.name for f in dataclasses.fields(RecentDevice)}
            for value in recents:
                if not isinstance(value, dict) or "busid" not in value:
                    continue
                kwargs = {k: v for k, v in value.items() if k in known}
                kwargs["busid"] = str(kwargs["busid"])
                if "last_seen" in kwargs:
                    kwargs["last_seen"] = str(kwargs["last_seen"])
                if "description" in kwargs:
                    kwargs["description"] = str(kwargs["description"])
                if "hwid" in kwargs:
                    kwargs["hwid"] = str(kwargs["hwid"])
                try:
                    settings.recent_devices.append(RecentDevice(**kwargs))
                except TypeError:
                    continue
            settings.recent_devices = settings.recent_devices[:MAX_RECENT_DEVICES]
        notif = raw.get("notifications")
        if isinstance(notif, dict):
            known = {f.name for f in dataclasses.fields(Notifications)}
            kwargs = {k: bool(v) for k, v in notif.items() if k in known}
            settings.notifications = Notifications(**kwargs)
        return settings

    def observe_usb_collisions(self, keys: set[str]) -> bool:
        if not keys.issubset(self._data.collided_usb_ids):
            self._data.collided_usb_ids.update(keys)
            self._collisions_dirty = True
        return self.flush_usb_collisions()

    @property
    def has_unsaved_usb_collisions(self) -> bool:
        return self._collisions_dirty

    def flush_usb_collisions(self) -> bool:
        return not self._collisions_dirty or self.save()

    def set_close_to_tray(self, enabled: bool) -> bool:
        return self._save_preference(self._data, "close_to_tray", enabled)

    def set_notification(self, name: str, enabled: bool) -> bool:
        return self._save_preference(self._data.notifications, name, enabled)

    def _save_preference(self, preferences, name: str, enabled: bool) -> bool:
        previous = getattr(preferences, name)
        setattr(preferences, name, enabled)
        if self.save():
            return True
        setattr(preferences, name, previous)
        return False

    def save(self) -> bool:
        """Atomically persist the current settings and emit :attr:`changed`."""
        if self._path is None:
            return False
        payload = {
            "close_to_tray": self._data.close_to_tray,
            "auto_attach": {
                busid: entry.to_dict()
                for busid, entry in self._data.auto_attach.items()
                if entry.keep_alive
            },
            "recent_devices": [d.to_dict() for d in self._data.recent_devices],
            "notifications": dataclasses.asdict(self._data.notifications),
            "collided_usb_ids": sorted(self._data.collided_usb_ids),
        }
        directory = os.path.dirname(self._path)
        tmp_path = None
        try:
            fd, tmp_path = tempfile.mkstemp(
                dir=directory, prefix=".settings-", suffix=".tmp"
            )
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2)
            os.replace(tmp_path, self._path)
        except OSError:
            if tmp_path is not None:
                with contextlib.suppress(OSError):
                    os.remove(tmp_path)
            return False
        self._collisions_dirty = False
        self.changed.emit()
        return True


# Process-wide singleton used across the app.
settings_store = SettingsStore()
