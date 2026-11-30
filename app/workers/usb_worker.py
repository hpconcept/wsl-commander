import json
import re
import subprocess
from collections import Counter
from dataclasses import dataclass
from enum import Enum

from PyQt6.QtCore import QThread, pyqtSignal

from app.models.usb_device import UsbDevice, UsbSnapshot, UsbSnapshotSource
from app.utils.elevation import run_or_elevate
from app.utils.hwid import hwid_from_instance_id
from app.utils.subprocess_runner import run_capture


def _run(args: list[str], timeout: int = 20) -> tuple[int, str, str]:
    try:
        result = run_capture(args, timeout)
        for enc in ("utf-8", "cp1252"):
            try:
                return (
                    result.returncode,
                    result.stdout.decode(enc).strip(),
                    result.stderr.decode(enc).strip(),
                )
            except UnicodeDecodeError:
                continue
        return (
            result.returncode,
            result.stdout.decode("utf-8", errors="replace").strip(),
            "",
        )
    except FileNotFoundError:
        return -1, "", "usbipd.exe not found. Please install usbipd-win."
    except subprocess.TimeoutExpired:
        return -1, "", "Command timed out."
    except OSError as exc:
        return -1, "", f"Could not run usbipd: {exc}"


def list_usb_devices() -> tuple[UsbSnapshot | None, str]:
    """Read one authoritative snapshot, with a text fallback for older CLIs."""
    devices, error = read_usb_state()
    if not error:
        return UsbSnapshot(tuple(devices), UsbSnapshotSource.STATE), ""
    if QThread.currentThread().isInterruptionRequested():
        return None, error
    rc, stdout, stderr = _run(["usbipd.exe", "list"])
    if rc != 0:
        return None, stderr or "Failed to list USB devices."
    return UsbSnapshot(tuple(parse_usbipd_list(stdout)), UsbSnapshotSource.LIST), ""


def read_usb_state() -> tuple[list[UsbDevice], str]:
    rc, stdout, stderr = _run(["usbipd.exe", "state"])
    if rc != 0:
        return [], stderr or "Failed to read USB device identity."
    try:
        return parse_usbipd_state(stdout), ""
    except ValueError as exc:
        return [], str(exc)


def parse_usbipd_state(stdout: str) -> list[UsbDevice]:
    try:
        state = json.loads(stdout)
    except json.JSONDecodeError as exc:
        raise ValueError("usbipd returned invalid JSON.") from exc
    if not isinstance(state, dict) or not isinstance(state.get("Devices"), list):
        raise ValueError("usbipd returned an invalid device snapshot.")
    devices = []
    for entry in state["Devices"]:
        if not isinstance(entry, dict):
            raise ValueError("usbipd returned an invalid device record.")
        busid = entry.get("BusId")
        if busid is None:
            # Disconnected bindings have a GUID, not an actionable bus ID.
            continue
        if not isinstance(busid, str) or not re.fullmatch(r"\d+-\d+(?:\.\d+)*", busid):
            raise ValueError("usbipd returned an invalid bus ID.")
        status = "Not shared"
        if entry.get("ClientIPAddress"):
            status = "Attached"
        elif entry.get("PersistedGuid"):
            status = "Shared"
        devices.append(
            UsbDevice(
                busid=busid,
                description=str(entry.get("Description") or ""),
                state=status,
                hwid=hwid_from_instance_id(str(entry.get("InstanceId") or "")),
            )
        )
    identities = Counter(device.hwid for device in devices)
    for device in devices:
        if device.hwid and identities[device.hwid] > 1:
            device.ambiguous_hwid = device.hwid
            device.hwid = ""
    return devices


def parse_usbipd_list(stdout: str) -> list[UsbDevice]:
    """Parse the output of ``usbipd list`` into :class:`UsbDevice` objects.

    Only connected rows have bus IDs and can be acted on by the USB page.
    """
    devices: list[UsbDevice] = []
    seen_busids: set[str] = set()
    in_section = False
    header_found = False

    for line in stdout.splitlines():
        stripped = line.strip()
        if not stripped:
            continue

        # Detect any recognised section header
        lower = stripped.lower()
        if lower.startswith("connected:"):
            in_section = True
            header_found = False
            continue
        if lower.startswith("persisted:"):
            break

        # Look for the column header row (BUSID … STATE)
        if in_section and "BUSID" in stripped.upper() and "STATE" in stripped.upper():
            header_found = True
            continue

        # Parse device rows after the header
        if in_section and header_found:
            # Split on 2+ spaces to handle spaces in device names
            parts = re.split(r"\s{2,}", stripped)
            if len(parts) >= 3:
                busid = parts[0].strip()
                # Skip if it's not a valid BUSID format (e.g., x-y)
                if not re.fullmatch(r"\d+-\d+(?:\.\d+)*", busid):
                    continue
                # Avoid duplicates (same busid can appear in both sections)
                if busid in seen_busids:
                    continue
                seen_busids.add(busid)
                # parts[1] is VID:PID, parts[2] is DEVICE, parts[3] is STATE
                description = parts[2].strip() if len(parts) > 2 else parts[1].strip()
                state = parts[3].strip() if len(parts) > 3 else "Unknown"
                devices.append(
                    UsbDevice(
                        busid=busid,
                        description=description,
                        state=state,
                    )
                )
    return devices


class ListUsbWorker(QThread):
    """Load a USB device snapshot."""

    result = pyqtSignal(UsbSnapshot)
    error = pyqtSignal(str)

    def run(self):
        snapshot, error = list_usb_devices()
        if snapshot is None:
            self.error.emit(error)
            return
        self.result.emit(snapshot)


class UsbAction(Enum):
    BIND = "bind"
    ATTACH = "attach"
    DETACH = "detach"
    UNBIND = "unbind"

    @property
    def removes_rule(self) -> bool:
        return self in (UsbAction.DETACH, UsbAction.UNBIND)

    @property
    def requires_admin(self) -> bool:
        return self in (UsbAction.BIND, UsbAction.UNBIND)


@dataclass(frozen=True)
class UsbCommand:
    action: UsbAction
    device: UsbDevice
    distro: str = ""
    force: bool = False
    automatic: bool = False


class UsbCommandWorker(QThread):
    """Validate a target immediately before invoking a USB mutation."""

    done = pyqtSignal(bool, str)

    def __init__(self, command: UsbCommand, parent=None):
        super().__init__(parent)
        self.command = command

    def run(self):
        command = self.command
        action, device = command.action, command.device
        if command.automatic and action is not UsbAction.ATTACH:
            self.done.emit(False, "Only Attach can run automatically.")
            return
        if (command.automatic or action.requires_admin) and not device.hwid:
            self.done.emit(
                False,
                "This command requires a verified USB device identity. Refresh and try again.",
            )
            return
        if device.hwid:
            devices, error = read_usb_state()
            if error:
                self.done.emit(False, error)
                return
            live = next(
                (candidate for candidate in devices if candidate.busid == device.busid),
                None,
            )
            if live is None or live.hwid != device.hwid:
                self.done.emit(
                    False,
                    f"The USB device at {device.busid} changed. Refresh and try again.",
                )
                return
            if command.automatic and live.state != "Shared":
                self.done.emit(
                    live.state == "Attached",
                    "The device is no longer available for auto-attach.",
                )
                return

        args = ["usbipd.exe", action.value]
        if action is UsbAction.ATTACH:
            args.append("--wsl")
            if command.distro:
                args.append(command.distro)
        args += ["--busid", device.busid]
        if action is UsbAction.BIND and command.force:
            args.append("--force")
        run = run_or_elevate if action.requires_admin else _run
        try:
            rc, stdout, stderr = run(args)
        except OSError as exc:
            self.done.emit(False, str(exc))
            return
        if rc == 0:
            self.done.emit(True, f"USB {action.value} completed for {device.busid}.")
        else:
            self.done.emit(
                False,
                stdout or stderr or f"Could not {action.value} device {device.busid}.",
            )
