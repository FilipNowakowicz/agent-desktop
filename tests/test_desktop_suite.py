import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts import desktop_suite


class DesktopSuiteTests(unittest.TestCase):
    def test_module_names_in_any_usual_form(self):
        names = ["test_ui", "tests.test_ui", "tests/test_mcp.py"]
        self.assertEqual(desktop_suite.modules(names), ["test_ui.py", "test_mcp.py"])
        self.assertIn("test_desktop_suite.py", desktop_suite.modules([]))
        with self.assertRaisesRegex(SystemExit, "test_absent"):
            desktop_suite.modules(["test_absent"])

    def test_missing_desktop_tools_stop_the_run(self):
        with tempfile.TemporaryDirectory() as empty:
            with mock.patch.dict(os.environ, {"PATH": empty}):
                with self.assertRaisesRegex(SystemExit, "labwc"):
                    desktop_suite.desktop_path()

    def test_modules_import_siblings_and_scripts_and_failures_are_named(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "tests").mkdir()
            (root / "scripts").mkdir()
            (root / "scripts" / "helper.py").write_text("")
            (root / "tests" / "test_shared.py").write_text("")
            (root / "tests" / "test_sample.py").write_text(
                "import unittest\n"
                "import test_shared\n"
                "from scripts import helper\n"
                "class T(unittest.TestCase):\n"
                "    def test_good(self): pass\n"
                "    def test_bad(self): self.fail()\n"
                "    def test_skip(self): self.skipTest('x')\n"
            )
            with (
                mock.patch.object(desktop_suite, "ROOT", root),
                mock.patch.object(desktop_suite, "LOGS", root),
            ):
                passed, line = desktop_suite.run_module("test_sample.py", os.environ)
                empty, _ = desktop_suite.run_module("test_shared.py", os.environ)
        self.assertFalse(passed)
        self.assertIn("3 tests, 1 skipped", line)
        self.assertIn("FAIL: test_bad", line)
        self.assertNotIn("ERROR", line)
        self.assertFalse(empty, "a module that runs no test must not pass")


if __name__ == "__main__":
    unittest.main()
