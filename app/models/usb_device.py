from dataclasses import dataclass
from enum import Enum


@dataclass
class UsbDevice:
    busid: str
    description: str
    state: str  # "Not shared", "Shared", "Attached", etc.
    # Stable hardware identity "VID:PID:serial"; "" when unknown.
    hwid: str = ""
    # Reported by multiple live rows, so it is usable only to defer history changes.
    ambiguous_hwid: str = ""

    @property
    def key(self) -> str:
        """Stable identity for this device: hwid when known, else busid.

        When the hardware identity is unavailable, this identifies a port.
        """
        return self.hwid or self.busid


class UsbSnapshotSource(Enum):
    STATE = "state"
    LIST = "list"


@dataclass(frozen=True)
class UsbSnapshot:
    devices: tuple[UsbDevice, ...]
    source: UsbSnapshotSource
