import unittest
from types import SimpleNamespace
from unittest.mock import patch

from app.utils import startup


class _Operation:
    def __init__(self, value):
        self.value = value

    def get(self):
        return self.value


class _Task:
    def __init__(self, state, after_request="ENABLED"):
        self.state = SimpleNamespace(name=state)
        self.after_request = after_request
        self.disabled = False

    def request_enable_async(self):
        return _Operation(SimpleNamespace(name=self.after_request))

    def disable(self):
        self.disabled = True


class PackagedStartupTests(unittest.TestCase):
    def setUp(self):
        for target, value in (("is_packaged", lambda: True), ("sys.platform", "win32")):
            patcher = patch(f"app.utils.startup.{target}", value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def _use(self, task):
        patcher = patch.object(
            startup, "_with_startup_task", lambda action: action(task)
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_state_comes_from_the_startup_task(self):
        self._use(_Task("ENABLED"))
        self.assertTrue(startup.is_registered())

    def test_enable_fails_when_the_user_disabled_it_in_windows(self):
        self._use(_Task("DISABLED_BY_USER", after_request="DISABLED_BY_USER"))
        self.assertFalse(startup.register())
        self.assertIn("Settings", startup.failure_message())

    def test_disable_turns_the_task_off(self):
        task = _Task("ENABLED")
        self._use(task)
        self.assertTrue(startup.unregister())
        self.assertTrue(task.disabled)

    def test_task_errors_are_reported_as_failure(self):
        with patch.object(startup, "_with_startup_task", side_effect=OSError):
            self.assertFalse(startup.is_registered())
            self.assertFalse(startup.register())


if __name__ == "__main__":
    unittest.main()
