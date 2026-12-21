"""The host reply warns about Firefox extensions that take keys as commands."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agent_desktop import cookies, core


class KeyboardExtensionTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        profile = self.root / "abc.default"
        profile.mkdir()
        (profile / "cookies.sqlite").write_bytes(b"")
        (self.root / "profiles.ini").write_text(
            "[Install1]\nDefault=abc.default\n\n"
            "[Profile0]\nName=default\nIsRelative=1\nPath=abc.default\n"
        )
        self.extensions = profile / "extensions.json"
        patcher = mock.patch.dict(os.environ, {"MOZ_APP_DATA": str(self.root)})
        patcher.start()
        self.addCleanup(patcher.stop)
        bridge = mock.patch(
            "agent_desktop.worker.person_firefox_bridge_profile",
            return_value=(None, None),
        )
        bridge.start()
        self.addCleanup(bridge.stop)

    def addons(self, *addons):
        self.extensions.write_text(json.dumps({"addons": list(addons)}))

    def test_an_active_tridactyl_is_named_with_advice(self):
        self.addons(
            {"id": "tridactyl.vim@cmcaine.co.uk", "active": True},
            {"id": "uBlock0@raymondhill.net", "active": True},
        )
        browser = core.person_browser()
        self.assertFalse(browser["dom"])
        self.assertEqual(browser["keyboard_extensions"], ["Tridactyl"])
        self.assertIn("ctrl+f", browser["keys"])
        self.assertIn("text field", browser["keys"])

    def test_disabled_or_unknown_extensions_add_nothing(self):
        self.addons(
            {"id": "tridactyl.vim@cmcaine.co.uk", "active": False},
            {"id": "uBlock0@raymondhill.net", "active": True},
        )
        self.assertNotIn("keys", core.person_browser())

    def test_no_profile_or_unreadable_list_adds_nothing(self):
        self.extensions.write_text("not json")
        self.assertEqual(cookies.keyboard_extensions(os.environ), [])
        (self.root / "profiles.ini").unlink()
        self.assertEqual(cookies.keyboard_extensions(os.environ), [])
        self.assertNotIn("keys", core.person_browser())


if __name__ == "__main__":
    unittest.main()
