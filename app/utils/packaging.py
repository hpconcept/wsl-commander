"""Detect whether the app is running from an installed MSIX package."""

import ctypes
import sys

# Returned by GetCurrentPackageFullName for a process without package identity.
_APPMODEL_ERROR_NO_PACKAGE = 15700


def is_packaged() -> bool:
    """Return *True* when the built app has MSIX package identity.

    A source run is never treated as packaged, even though a Python installed
    from the Microsoft Store has a package identity of its own.
    """
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return False
    length = ctypes.c_uint32(0)
    result = ctypes.windll.kernel32.GetCurrentPackageFullName(
        ctypes.byref(length), None
    )
    return result != _APPMODEL_ERROR_NO_PACKAGE
