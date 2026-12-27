"""Page dialogs: alert, confirm, prompt and "leave this page?"."""

import http.server
import json
import os
import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from test_runtime import keep_logs, wait_for

from agent_desktop import browser, core
from agent_desktop.worker import owned_processes

# A fake token, joined at run time so that secret scanners don't flag it.
PLANTED = "ghp_" + "FAKE0000000000000000000000000000fake"
PAGE = f"""<!doctype html><title>Items</title>
<button id=delete onclick="document.title='confirm ' + confirm('Delete 3 items?')">
Delete</button>
<button id=name onclick="document.title='prompt ' + prompt('New name?', 'old')">
Rename</button>
<button id=key onclick="alert('Your key: {PLANTED}')">Key</button>
<button id=late onclick="setTimeout(() => {{document.title = 'late ' +
  confirm('Late?')}}, 700)">Late</button>
<button id=loop onclick="for (let i = 0; i < 8; i++) alert('Again ' + i)">Loop</button>
<button id=missing disabled>Nothing</button><input id=field>
<iframe src=/frame></iframe>"""
FRAME = "<button id=inner onclick=\"alert('In a frame')\">Inner</button>"
ONLOAD = (
    "<title>New</title><script>document.title='got ' + confirm('Now?')</script>Text"
)
UNSAVED = """<!doctype html><title>Unsaved</title><input id=field>
<script>addEventListener("beforeunload", (e) => e.preventDefault())</script>"""


def bridge(own_tabs=None):
    """A Browser whose socket is a fake; the caller queues what it receives."""
    made = browser.Browser.__new__(browser.Browser)
    made.next_id = 0
    made.dialogs, made.dialogs_omitted = [], 0
    made.left_open, made.frame_tabs = set(), {"frame": "tab"}
    made.own_tabs = own_tabs
    made.socket = mock.Mock()
    return made


def opened(context="tab", kind="confirm", message="Sure?"):
    return json.dumps(
        {
            "method": "browsingContext.userPromptOpened",
            "params": {"context": context, "type": kind, "message": message},
        }
    )


class PromptEventTests(unittest.TestCase):
    def answers(self, made):
        sent = [json.loads(c.args[0]) for c in made.socket.send.call_args_list]
        return [s["params"] for s in sent if s["method"].endswith("handleUserPrompt")]

    def test_a_dialog_is_dismissed_and_reported_while_a_command_waits(self):
        made = bridge()
        made.socket.recv.side_effect = [opened(), json.dumps({"id": 1, "result": {}})]
        made.command("script.evaluate", {"target": {"context": "tab"}})
        self.assertEqual(self.answers(made), [{"context": "tab", "accept": False}])
        self.assertEqual(
            made.take_dialogs(),
            {"dialogs": [{"type": "confirm", "text": "Sure?", "accepted": False}]},
        )
        self.assertEqual(made.take_dialogs(), {})

    def test_the_persons_own_dialogs_are_left_to_them(self):
        made = bridge(own_tabs={"tab"})
        made.socket.recv.side_effect = [opened("theirs")]
        with self.assertRaisesRegex(browser.BrowserError, "the person's"):
            made.command("script.evaluate", {"target": {"context": "theirs"}})
        with self.assertRaisesRegex(browser.BrowserError, "the person's"):
            made.command("script.evaluate", {"target": {"context": "theirs"}})
        self.assertEqual(self.answers(made), [])
        self.assertEqual(made.take_dialogs(), {})
        # Other tabs go on, and dialogs in the agent's tab and its frames are answered.
        made.socket.recv.side_effect = [
            opened("frame"),
            '{"id": 4, "result": {}}',
        ]
        made.next_id = 3
        made.command("script.evaluate", {"target": {"context": "tab"}})
        self.assertEqual(self.answers(made), [{"context": "frame", "accept": False}])


@unittest.skipUnless(
    all(shutil.which(t) for t in ("labwc", "grim", "dbus-daemon", "firefox")),
    "desktop tools or Firefox unavailable",
)
class DialogTests(unittest.TestCase):
    def setUp(self):
        class Site(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                pages = {"/": PAGE, "/frame": FRAME, "/unsaved": UNSAVED}
                pages["/onload"] = ONLOAD
                data = pages.get(self.path, "<title>Other</title>").encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *_):
                pass

        self.temporary = tempfile.TemporaryDirectory(prefix="desktop-dialogs-")
        self.root = Path(self.temporary.name)
        self.previous = {
            k: os.environ.get(k) for k in ("AGENT_DESKTOP_STATE_DIR", "XDG_RUNTIME_DIR")
        }
        (self.root / "runtime").mkdir(mode=0o700)
        os.environ["AGENT_DESKTOP_STATE_DIR"] = str(self.root / "state")
        os.environ["XDG_RUNTIME_DIR"] = str(self.root / "runtime")
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.session = core.create()["session"]
        self.token = core.manifest(self.session)["token"]
        self.browser("start", url=self.url)
        self.assertTrue(self.browser("wait", selector="#delete")["satisfied"])

    def tearDown(self):
        keep_logs(self, self.root, self.session)
        core.destroy(self.session)
        wait_for(lambda: not owned_processes(self.token))
        self.server.shutdown()
        self.server.server_close()
        for key, value in self.previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.temporary.cleanup()

    def browser(self, action, **arguments):
        return core.request(self.session, "browser", action=action, **arguments)

    def test_dialogs_are_dismissed_unless_accepted(self):
        shown = {"type": "confirm", "text": "Delete 3 items?"}
        reply = self.browser("click", selector="#delete")
        self.assertEqual(reply["dialogs"], [{**shown, "accepted": False}])
        self.assertEqual(reply["title"], "confirm false")
        reply = self.browser("click", selector="#delete", dialog="accept")
        self.assertEqual(reply["dialogs"], [{**shown, "accepted": True}])
        self.assertEqual(reply["title"], "confirm true")
        # For that action only.
        reply = self.browser("click", selector="#delete")
        self.assertEqual(reply["title"], "confirm false")
        for arguments, title in (
            ({}, "prompt null"),
            ({"dialog": "accept"}, "prompt old"),
            ({"dialog": "accept", "value": "new"}, "prompt new"),
        ):
            with self.subTest(title):
                reply = self.browser("click", selector="#name", **arguments)
                self.assertEqual(reply["title"], title)
                self.assertEqual(reply["dialogs"][0]["type"], "prompt")
        with self.assertRaisesRegex(core.DesktopError, "dialog must be"):
            self.browser("click", selector="#delete", dialog="yes")
        self.assertNotIn("dialogs", self.browser("text"))

    def test_text_is_hidden_and_a_loop_is_bounded(self):
        reply = self.browser("click", selector="#key")
        self.assertNotIn(PLANTED, json.dumps(reply))
        self.assertIn("Your key: <hidden", reply["dialogs"][0]["text"])
        reply = self.browser("click", selector="#loop")
        self.assertEqual(len(reply["dialogs"]), 5, reply)
        self.assertEqual(reply["dialogs_omitted"], 3)
        reply = self.browser("click", selector="#inner")
        self.assertEqual(reply["dialogs"][0]["text"], "In a frame")

    def test_a_late_dialog_is_reported_by_the_next_action(self):
        self.browser("click", selector="#late")
        wait_for(lambda: self.browser("text").get("dialogs"), timeout=10)
        self.assertEqual(self.browser("text")["title"], "late false")
        # An action's accept is not for a dialog that was already open.
        self.browser("click", selector="#late")
        threading.Event().wait(1.5)
        reply = self.browser("click", selector="#delete", dialog="accept")
        self.assertEqual(
            [(d["text"], d["accepted"]) for d in reply["dialogs"]],
            [("Late?", False), ("Delete 3 items?", True)],
        )
        # A wait takes one that is open, or opens while it waits.
        self.browser("click", selector="#late")
        reply = self.browser("wait", text="late true", dialog="accept")
        self.assertTrue(reply["satisfied"], reply)

    def test_a_dialog_of_the_page_firefox_starts_with_is_dismissed(self):
        # It can open before there is a connection to report it.
        first, self.session = self.session, core.create()["session"]
        try:
            reply = self.browser("start", url=f"{self.url}/onload")
            wait_for(lambda: self.browser("text")["title"] == "got false", timeout=10)
            self.assertFalse(reply["dialogs"][0]["accepted"], reply)
        finally:
            core.destroy(self.session)
            self.session = first

    def test_an_error_and_a_batch_say_it_too(self):
        self.browser("click", selector="#late")
        threading.Event().wait(1.5)
        with self.assertRaisesRegex(core.DesktopError, "disabled.*Late\\?"):
            self.browser("click", selector="#missing")
        done = self.browser(
            "steps",
            steps=[
                {"action": "click", "selector": "#delete", "dialog": "accept"},
                {"action": "click", "selector": "#delete"},
            ],
        )
        self.assertIsNone(done["stopped"], done)
        self.assertEqual(
            [r["dialogs"][0]["accepted"] for r in done["results"]], [True, False]
        )

    def test_a_page_that_asks_before_leaving_traps_nothing(self):
        for leave in ("open", "close", "download"):
            with self.subTest(leave):
                self.browser("open", url=f"{self.url}/unsaved", new_tab=True)
                # Firefox asks only after the page was used.
                self.browser("fill", selector="#field", value="draft")
                if leave == "open":
                    reply = self.browser("open", url=f"{self.url}/other")
                    self.assertEqual(reply["title"], "Other")
                    self.assertEqual(reply["dialogs"][0]["type"], "beforeunload")
                    self.assertTrue(reply["dialogs"][0]["accepted"])
                elif leave == "close":
                    self.assertTrue(self.browser("close")["closed"])
                    self.browser("tabs", tab=0)
                else:
                    with self.assertRaisesRegex(core.DesktopError, "opened a page"):
                        self.browser("download", url=f"{self.url}/other", timeout=20)


if __name__ == "__main__":
    unittest.main()
