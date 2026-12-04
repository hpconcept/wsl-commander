"""USB identity from the device instance path.

usbipd bus IDs (``3-4``) name a *port*, not a device: the same stick
re-enumerated on a different port gets a new bus ID, and a different device
can take the old one.  Auto-attach entries and recent-device history need an
identity that survives re-plugging, so the app keys everything on an *hwid*
derived from the Windows device instance path that ``usbipd state`` reports:

    USB\\VID_046D&PID_0836\\0947FA90   -> "046d:0836:0947FA90" (real serial)
    USB\\VID_413C&PID_B06E\\6&306E0096&3&5
                                       -> "port:USB\\VID_413C&PID_B06E\\6&306E0096&3&5"

Serials that are really PCI-style location paths (``8&136C542B&0&1``) change
with the port. These identities match a device model at its original
location and cannot follow an individual unit to a different port.
"""

import re

_VIDPID_RE = re.compile(r"VID_([0-9A-Fa-f]{4})&PID_([0-9A-Fa-f]{4})")
# "8&136C542B&0&1" / "6&306E0096&3&5": PCI-style location instance paths.
_LOCATION_SERIAL_RE = re.compile(r"^[0-9a-fA-F]+&[0-9a-zA-Z]+(&[0-9a-fA-F]+){1,2}$")


def hwid_from_instance_id(instance_id: str) -> str:
    """Return the stable hwid for a Windows device instance path, or ""."""
    if not instance_id:
        return ""
    parts = instance_id.split("\\")
    if len(parts) != 3 or parts[0].upper() != "USB":
        return ""
    match = _VIDPID_RE.fullmatch(parts[1])
    if match is None:
        return ""
    vid, pid = match.group(1).lower(), match.group(2).lower()
    serial = parts[2].strip().upper()
    if not serial:
        return ""
    if _LOCATION_SERIAL_RE.fullmatch(serial):
        return f"port:{instance_id.upper()}"
    return f"{vid}:{pid}:{serial}"
