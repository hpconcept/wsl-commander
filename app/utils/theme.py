"""Colours shared by the UI: the Windows accent colour and status colours.

Status colours are ``(light theme, dark theme)`` pairs, ready to unpack into
``setTextColor`` on Fluent labels.
"""

import sys

from qfluentwidgets import isDarkTheme, setThemeColor

# Windows' default blue, used when the accent colour cannot be read.
DEFAULT_ACCENT = "#0078D4"

SUCCESS = ("#0F7B0F", "#6CCB5F")
CAUTION = ("#9D5D00", "#FCE100")
WARNING = ("#BC4B09", "#FF9E5E")
CRITICAL = ("#C42B1C", "#FF99A4")
SECONDARY = ("#5D5D5D", "#ABABAB")

_DWM_KEY = r"Software\Microsoft\Windows\DWM"


def system_accent_color() -> str:
    """Return the current user's Windows accent colour as ``#RRGGBB``."""
    if sys.platform != "win32":
        return DEFAULT_ACCENT
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _DWM_KEY) as key:
            value, _ = winreg.QueryValueEx(key, "AccentColor")
    except OSError:
        return DEFAULT_ACCENT
    if not isinstance(value, int):
        return DEFAULT_ACCENT
    # The DWORD is stored as 0xAABBGGRR.
    red, green, blue = value & 0xFF, (value >> 8) & 0xFF, (value >> 16) & 0xFF
    return f"#{red:02X}{green:02X}{blue:02X}"


def apply_accent_color() -> None:
    """Use the Windows accent colour for all Fluent controls."""
    setThemeColor(system_accent_color())


def themed(colors: tuple[str, str]) -> str:
    """Pick the colour of a ``(light, dark)`` pair for the active theme."""
    light, dark = colors
    return dark if isDarkTheme() else light
