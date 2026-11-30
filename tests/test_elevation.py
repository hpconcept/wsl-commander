import unittest
from unittest.mock import Mock, patch

from app.utils import elevation


class ElevationTests(unittest.TestCase):
    def test_timeout_keeps_handle_until_elevated_process_exits(self):
        kernel = Mock()
        shell = Mock()
        windll = Mock(kernel32=kernel, shell32=shell)
        waits = []

        def launch(info):
            info._obj.hProcess = 42
            return True

        def wait(handle, duration):
            self.assertEqual(handle.value, 42)
            kernel.CloseHandle.assert_not_called()
            kernel.GetExitCodeProcess.assert_not_called()
            waits.append(duration.value)
            return 0x102 if len(waits) == 1 else 0

        def exit_code(_handle, result):
            result._obj.value = 7
            return True

        shell.ShellExecuteExW.side_effect = launch
        kernel.WaitForSingleObject.side_effect = wait
        kernel.GetExitCodeProcess.side_effect = exit_code
        with (
            patch.object(elevation.ctypes, "windll", windll, create=True),
            patch.object(elevation.shutil, "which", return_value=r"C:\usbipd.exe"),
        ):
            self.assertEqual(elevation.run_elevated(["usbipd.exe", "bind"]), (7, ""))
        self.assertEqual(waits, [30000, 0xFFFFFFFF])
        kernel.CloseHandle.assert_called_once()
