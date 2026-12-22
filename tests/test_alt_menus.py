"""Alt and a letter opens the menu with that letter, also before any pointer use."""

import shutil
import unittest

from test_runtime import wait_for
from test_ui import UISessionTest

from agent_desktop import core
from agent_desktop.worker import find_registryd


@unittest.skipUnless(
    all(shutil.which(t) for t in ("labwc", "grim", "dbus-daemon", "mousepad"))
    and find_registryd(),
    "desktop tools, mousepad or at-spi2-core unavailable",
)
class AltMenuTests(UISessionTest):
    def setUp(self):
        super().setUp()
        core.request(self.session, "launch", argv=["mousepad", "--disable-server"])
        opened = core.wait(self.session, title="Mousepad", stable_ms=300, timeout=20)
        self.assertTrue(opened["satisfied"], opened)

    def open_menu(self):
        """The name of the menu that is open: the selected item of the menu bar."""

        def selected():
            nodes = core.request(self.session, "ui")["nodes"]
            return [
                n["name"]
                for n in nodes
                if n["role"] == "menu" and "selected" in n["states"]
            ]

        names = wait_for(selected)
        self.assertEqual(len(names), 1, names)
        return names[0]

    def test_chords_before_the_pointer_moved(self):
        for key, menu in (("alt+e", "Edit"), ("alt+s", "Search"), ("alt+f", "File")):
            with self.subTest(key=key):
                core.request(self.session, "key", key=key)
                core.wait(self.session, stable_ms=300, timeout=3)
                self.assertEqual(self.open_menu(), menu)
                core.request(self.session, "key", key="Escape", repeat=2)
                core.wait(self.session, stable_ms=300, timeout=3)

    def test_a_held_alt(self):
        core.request(self.session, "key_down", key="alt")
        core.request(self.session, "key", key="e")
        core.wait(self.session, stable_ms=300, timeout=3)
        core.request(self.session, "key_up", key="alt")
        self.assertEqual(self.open_menu(), "Edit")


if __name__ == "__main__":
    unittest.main()
