"""A failed element wait names the argument that would have matched."""

import shutil
import unittest
from unittest import mock

from test_runtime import wait_for
from test_ui import UISessionTest

from agent_desktop import core
from agent_desktop.worker import find_registryd

SECRET = "ghp_" + "a1B2c3D4e5" * 4
PARAGRAPH = {
    "id": "n1",
    "role": "paragraph",
    "name": "",
    "states": ["editable"],
    "text": f"Quarterly report {SECRET}",
}
LABEL = {"id": "n2", "role": "label", "name": "Saved", "states": []}
SLIDER = {"id": "n3", "role": "slider", "name": "Volume", "states": [], "value": 42.0}


class HintTests(unittest.TestCase):
    """The wait itself, on a fixed UI tree (no desktop)."""

    def replies(self, session, operation, controller=None, **arguments):
        if operation == "ui":
            nodes = [PARAGRAPH, LABEL, SLIDER]
            return {"nodes": nodes, "truncated": False, "unreadable": 0}
        return {"observation": "o1", "windows": [], "delivered": True}

    def run(self, result=None):
        with mock.patch.object(core, "request", self.replies):
            return super().run(result)

    def failed(self, **conditions):
        reply = core.wait("session", timeout=0, **conditions)
        self.assertFalse(reply["satisfied"], reply)
        self.assertEqual(reply["reason"], "no element")
        self.assertEqual(reply["elements"], [])
        return reply

    def test_a_name_that_is_a_text_or_value(self):
        hint = self.failed(element="Quarterly")["hint"]
        self.assertRegex(hint, "in its text: use text instead of element")
        hint = self.failed(element="42", role="slider")["hint"]
        self.assertRegex(hint, "in its value: use text instead of element")
        self.assertIn("hint", self.failed(element="Quarterly", exact=True))

    def test_a_text_that_is_a_name(self):
        hint = self.failed(text="Saved")["hint"]
        self.assertRegex(hint, "in its name: use element instead of text")

    def test_the_suggested_call_matches(self):
        self.assertTrue(core.wait("session", timeout=0, text="Quarterly")["satisfied"])
        self.assertTrue(core.wait("session", timeout=0, element="Saved")["satisfied"])

    def test_no_hint_where_it_would_not_help(self):
        for conditions in (
            {"element": "Absent"},
            {"text": "Absent"},
            {"role": "button"},
            {"element": "Quarterly", "role": "label"},
            {"element": "Quarterly", "state": "checked"},
            {"element": "Quarterly", "text": "Saved"},
        ):
            with self.subTest(conditions=conditions):
                self.assertNotIn("hint", self.failed(**conditions))

    def test_the_hint_quotes_nothing(self):
        for words in ("Quarterly", SECRET):
            hint = self.failed(element=words)["hint"]
            self.assertNotIn("Quarterly", hint)
            self.assertNotIn(SECRET[:8], hint)
            self.assertLess(len(hint), 200)

    def test_an_unmet_expectation_has_it(self):
        steps = [
            {
                "action": "key",
                "key": "Return",
                "expect": {"element": "Quarterly", "timeout": 0},
            }
        ]
        stopped = core.dispatch_steps("session", steps, "o1", None)["stopped"]
        self.assertTrue(stopped["expectation"])
        self.assertIn("use text instead of element", stopped["hint"])


@unittest.skipUnless(
    all(shutil.which(t) for t in ("labwc", "grim", "dbus-daemon", "zenity"))
    and find_registryd(),
    "desktop tools, zenity or at-spi2-core unavailable",
)
class HintDesktopTests(UISessionTest):
    def test_the_text_of_a_field_and_the_name_of_a_button(self):
        core.request(
            self.session,
            "launch",
            argv=["zenity", "--entry", "--title=Hint", "--entry-text=Ada Lovelace"],
        )
        wait_for(
            lambda: core.wait(self.session, text="Ada Lovelace", timeout=1)["satisfied"]
        )
        name = core.wait(self.session, title="Hint", element="Ada Lovelace", timeout=1)
        self.assertEqual(name["reason"], "no element", name)
        self.assertIn("use text instead of element", name["hint"])
        text = core.wait(self.session, title="Hint", text="Cancel", timeout=1)
        self.assertEqual(text["reason"], "no element", text)
        self.assertIn("use element instead of text", text["hint"])


if __name__ == "__main__":
    unittest.main()
