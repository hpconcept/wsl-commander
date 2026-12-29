import unittest
from unittest.mock import patch

from app.utils import theme


class SystemAccentColorTests(unittest.TestCase):
    def test_registry_value_is_read_as_abgr(self):
        with (
            patch.object(theme.sys, "platform", "win32"),
            patch("winreg.OpenKey"),
            patch("winreg.QueryValueEx", return_value=(0xFFCE7332, 4)),
        ):
            self.assertEqual(theme.system_accent_color(), "#3273CE")

    def test_missing_value_falls_back_to_windows_blue(self):
        with (
            patch.object(theme.sys, "platform", "win32"),
            patch("winreg.OpenKey", side_effect=OSError),
        ):
            self.assertEqual(theme.system_accent_color(), theme.DEFAULT_ACCENT)

    def test_themed_picks_colour_for_active_theme(self):
        with patch.object(theme, "isDarkTheme", return_value=True):
            self.assertEqual(theme.themed(theme.SUCCESS), theme.SUCCESS[1])
        with patch.object(theme, "isDarkTheme", return_value=False):
            self.assertEqual(theme.themed(theme.SUCCESS), theme.SUCCESS[0])


if __name__ == "__main__":
    unittest.main()
