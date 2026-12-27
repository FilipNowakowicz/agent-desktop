"""Browser bridge: a private Firefox driven through WebDriver BiDi (real browser)."""

import functools
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from test_runtime import keep_logs, wait_for

from agent_desktop import browser as bidi
from agent_desktop import core, mcp_server
from agent_desktop.worker import BIDI_LISTENING, owned_processes

PAGE = """<!doctype html><meta charset="utf-8"><title>Bridge form</title>
<h1>Order</h1>
<p><label>Full name <input id="fullname"></label></p>
<p><label>Secret <input id="secret" type="password"></label></p>
<p><label>Size <select id="size"><option>S</option><option>M</option>
<option>L</option></select></label></p>
<p><label><input id="terms" type="checkbox"> Accept terms</label></p>
<p><button id="save">Save</button> <button disabled>Delete</button>
<button>Save draft</button></p>
<p id="out"></p>
<script>
save.onclick = () => {
  out.textContent = [fullname.value, size.value, terms.checked, secret.value.length].join("|");
  document.title = "Saved";
};
</script>
"""


@unittest.skipUnless(
    all(shutil.which(t) for t in ("labwc", "grim", "dbus-daemon", "firefox")),
    "desktop tools or Firefox unavailable",
)
class BrowserTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="desktop-browser-")
        self.root = Path(self.temporary.name)
        self.previous = {
            k: os.environ.get(k) for k in ("AGENT_DESKTOP_STATE_DIR", "XDG_RUNTIME_DIR")
        }
        (self.root / "runtime").mkdir(mode=0o700)
        os.environ["AGENT_DESKTOP_STATE_DIR"] = str(self.root / "state")
        os.environ["XDG_RUNTIME_DIR"] = str(self.root / "runtime")
        self.session = core.create()["session"]
        self.token = core.manifest(self.session)["token"]
        self.page = self.root / "form.html"
        self.page.write_text(PAGE)

    def tearDown(self):
        keep_logs(self, self.root, self.session)
        core.destroy(self.session)
        wait_for(lambda: not owned_processes(self.token))
        for key, value in self.previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.temporary.cleanup()

    def browser(self, action, **arguments):
        return core.request(self.session, "browser", action=action, **arguments)

    def test_click_on_a_covered_element_is_refused_before_input(self):
        # A modal over the target would take a pointer click; the bridge must
        # refuse rather than report the hidden element as clicked.
        self.page.write_text(
            '<title>Covered</title><p id="out">none</p>'
            '<button id="under" style="position:absolute;left:100px;top:100px;'
            'width:120px;height:40px" onclick="out.textContent=\'under\'">Under</button>'
            '<input id="field" style="position:absolute;left:100px;top:200px">'
            '<div id="modal" style="position:fixed;inset:0;background:#0006">'
            '<button id="over" style="position:absolute;left:90px;top:95px;'
            'width:150px;height:50px" onclick="out.textContent=\'over\'">Over</button>'
            '<button id="close" onclick="modal.remove()">Close</button></div>'
        )
        self.browser("start", url=self.page.as_uri())
        self.assertTrue(
            self.browser("wait", selector="#under", timeout=20)["satisfied"]
        )
        for action, extra in (("click", {}), ("fill", {"value": "x"})):
            target = "#under" if action == "click" else "#field"
            with self.assertRaisesRegex(
                core.DesktopError, "covered: .*#over|covered: .*modal"
            ):
                self.browser(action, selector=target, **extra)
        self.assertEqual(self.browser("text", selector="#out")["text"], "none")
        self.assertEqual(
            self.browser("find", selector="#field")["items"][0].get("value", ""), ""
        )
        self.browser("click", selector="#close")
        self.assertTrue(self.browser("click", selector="#under")["delivered"])
        self.assertEqual(self.browser("text", selector="#out")["text"], "under")

    def test_a_modal_that_opens_under_the_click_does_not_get_it(self):
        # It opens after the cover check: on the pointer's move, just before the press.
        self.page.write_text(
            '<title>Late</title><p id="out">none</p><input id="field">'
            '<button id="next" onclick="out.textContent=\'next\'">Next</button>'
            '<div id="modal" style="display:none;position:fixed;inset:0"'
            " onpointerdown=\"out.textContent='modal'\""
            " onclick=\"out.textContent='modal'\"></div>"
            "<script>for (const e of [next, field]) e.onpointermove = () => "
            '{modal.style.display = "block"};</script>'
        )
        self.browser("start")
        for action, target, extra in (
            ("click", "#next", {}),
            ("fill", "#field", {"value": "x"}),
        ):
            with self.subTest(action):
                self.browser("open", url=self.page.as_uri())
                with self.assertRaisesRegex(
                    core.DesktopError, "covered: .*modal.*stopped before the page"
                ) as caught:
                    self.browser(action, selector=target, **extra)
                self.assertNotIsInstance(caught.exception, core.DeliveryUnknown)
                self.assertEqual(self.browser("text", selector="#out")["text"], "none")

    def test_label_and_its_control_are_not_covering_each_other(self):
        # Custom controls: a styled span inside the label over a hidden
        # checkbox, and an input stretched over its own label.
        self.page.write_text(
            '<title>Labels</title><label style="position:relative;display:inline-block">'
            '<input id="hidden" type="checkbox" style="position:absolute;opacity:0">'
            '<span style="position:absolute;inset:0;width:20px;height:20px">x</span>'
            "Styled</label><br><br>"
            '<label id="under-label" for="wide" style="display:inline-block;'
            'position:relative;width:200px">Wide label</label>'
            '<input id="wide" type="checkbox" style="position:absolute;'
            'left:8px;top:40px;width:220px;height:30px;opacity:0.01">'
        )
        self.browser("start", url=self.page.as_uri())
        self.assertTrue(self.browser("wait", selector="#wide", timeout=20)["satisfied"])
        self.assertTrue(self.browser("click", selector="#hidden")["delivered"])
        self.assertTrue(self.browser("click", selector="#under-label")["delivered"])

    def test_delayed_wait_exceeds_old_socket_timeout(self):
        self.page.write_text(
            '<title>Delayed</title><p id="out">pending</p>'
            '<script>setTimeout(() => {out.textContent = "ready"}, 31000)</script>'
        )
        self.browser("start", url=self.page.as_uri())
        result = self.browser("wait", text="ready", exact=True, timeout=60)
        self.assertTrue(result["satisfied"], result)

    def test_input_receipt_survives_optional_capture_failure(self):
        self.browser("start", url=self.page.as_uri())
        delivered = self.browser("fill", selector="#fullname", value="received once")
        with mock.patch.object(
            mcp_server, "call", side_effect=core.DesktopError("capture failed")
        ):
            result = mcp_server.looked(self.session, delivered, True)
        self.assertTrue(result["delivered"])
        self.assertEqual(result["observation_error"], "capture failed")
        self.assertEqual(
            self.browser("find", selector="#fullname")["items"][0]["value"],
            "received once",
        )

    def test_fill_and_submit_a_form_without_coordinates(self):
        with self.assertRaisesRegex(core.DesktopError, "start"):
            self.browser("tabs")
        started = self.browser("start", url=self.page.as_uri())
        self.assertEqual(len(started["tabs"]), 1)
        self.assertTrue(
            self.browser("wait", selector="#fullname", timeout=20)["satisfied"]
        )
        filled = self.browser("fill", text="Full name", value="Grace Hopper ✓")
        self.assertEqual(filled["now"]["value"], "Grace Hopper ✓")
        secret = self.browser("fill", selector="#secret", value="hunter2")
        self.assertNotIn("value", secret["now"])
        self.assertNotIn("value", secret["element"])
        # Refused before anything changes, so never reported as uncertain.
        for selector, value, reason in (
            ("#size", "XXL", "No option 'XXL'"),
            ("#fullname", "L", "select needs a <select>"),
        ):
            with self.assertRaisesRegex(core.DesktopError, reason) as refused:
                self.browser("select", selector=selector, value=value)
            self.assertNotIsInstance(refused.exception, core.DeliveryUnknown)
        self.browser("select", selector="#size", value="L")
        self.assertTrue(self.browser("click", selector="#terms")["now"]["checked"])
        # Ambiguous and disabled targets are refused; nothing is clicked.
        with self.assertRaisesRegex(core.DesktopError, "2 elements match"):
            self.browser("click", text="Save")
        with self.assertRaisesRegex(core.DesktopError, "disabled"):
            self.browser("click", text="Delete", exact=True)
        clicked = self.browser("click", text="Save", exact=True)
        self.assertTrue(clicked["delivered"])
        saved = self.browser("wait", text="Grace Hopper ✓|L|true|7", timeout=10)
        self.assertTrue(saved["satisfied"], saved)
        text = self.browser("text")
        self.assertIn("Grace Hopper ✓|L|true|7", text["text"])
        self.assertEqual(text["title"], "Saved")
        found = self.browser("find", selector="select")
        self.assertEqual(found["items"][0]["options"], ["S", "M", "L"])
        opened = self.browser("open", url="about:blank", new_tab=True)
        self.assertEqual(opened["url"], "about:blank")
        self.assertEqual(len(self.browser("tabs")["tabs"]), 2)

    def test_send_moves_a_secret_without_returning_it(self):
        planted = "tskey-auth-PLANTED0123456789"
        self.page.write_text(
            '<title>Key</title><h1>Your key</h1><pre id="key">\n'
            + planted
            + "\n</pre><pre>other</pre>"
            '<button id="copy" onclick="navigator.clipboard.writeText('
            "key.textContent.trim()).then(() => {state.textContent = 'Copied'}, "
            "(e) => {state.textContent = 'Failed ' + e})\">"
            'Copy</button><p id="state"></p>'
        )
        self.browser("start", url=self.page.as_uri())
        self.assertTrue(self.browser("wait", selector="#key", timeout=20)["satisfied"])
        home = Path(
            core.manifest(self.session)["home"]
            or core.session_path(self.session) / "home"
        )
        replies = []
        sent = self.browser("send", selector="#key", to_file="key.txt")
        replies.append(sent)
        self.assertEqual(sent["bytes"], len(planted))
        self.assertEqual(sent["prefix"], "tske")
        written = home / "key.txt"
        self.assertEqual(written.read_text(), planted)
        self.assertEqual(written.stat().st_mode & 0o777, 0o600)
        # An existing file is kept unless overwrite; ambiguity lists nothing.
        with self.assertRaisesRegex(core.DesktopError, "exists") as refused:
            self.browser("send", selector="#key", to_file="~/key.txt")
        replies.append(str(refused.exception))
        with self.assertRaisesRegex(core.DesktopError, "2 visible") as refused:
            self.browser("send", selector="pre", to_file="other.txt")
        replies.append(str(refused.exception))
        self.assertFalse((home / "other.txt").exists())
        # A command that echoes its input: its output is discarded.
        echoed = self.browser(
            "send",
            selector="#key",
            reveal=0,
            to_command=[
                "sh",
                "-c",
                'tee "$HOME/stdin.txt"; tee /dev/stderr <"$HOME/stdin.txt"',
            ],
        )
        replies.append(echoed)
        self.assertEqual(echoed["exit_status"], 0)
        self.assertNotIn("prefix", echoed)
        self.assertEqual((home / "stdin.txt").read_text(), planted)
        # The clipboard source, after a page's Copy button.
        self.browser("click", selector="#copy")
        copied = self.browser("wait", text="Copied", timeout=10)
        self.assertTrue(copied["satisfied"], self.browser("text", selector="#state"))
        clipped = self.browser(
            "steps",
            steps=[{"action": "send", "source": "clipboard", "to_file": "clip.txt"}],
        )
        replies.append(clipped)
        self.assertIsNone(clipped["stopped"], clipped)
        self.assertEqual((home / "clip.txt").read_text(), planted)
        for reply in replies:
            self.assertNotIn(planted, json.dumps(reply))
        # Nothing the runtime keeps holds it: traces, journals, logs, records.
        leaks = []
        for path in self.root.rglob("*"):
            if (
                not path.is_file()
                or path.is_symlink()
                or home in path.parents
                or path == self.page
            ):
                continue
            try:
                if planted.encode() in path.read_bytes():
                    leaks.append(path)
            except OSError:
                continue
        self.assertEqual(leaks, [])

    def test_send_hides_the_file_from_effect_reports(self):
        planted = "tskey-client-PLANTEDEFFECTS42"
        self.page.write_text(f'<title>Key</title><pre id="key">{planted}</pre>')
        with mock.patch.dict(os.environ, {"AGENT_DESKTOP_EFFECTS": "1"}):
            session = core.create()["session"]
        token = core.manifest(session)["token"]
        try:
            request = functools.partial(core.request, session, "browser")
            request(action="start", url=self.page.as_uri())
            self.assertTrue(
                request(action="wait", selector="#key", timeout=20)["satisfied"]
            )
            sent = request(action="send", selector="#key", to_file="key.txt")
            self.assertNotIn(planted, json.dumps(sent))
            listed = [
                f for f in sent["effects"].get("files", []) if f["path"] == "~/key.txt"
            ]
            self.assertEqual(listed[0]["content"], "hidden", sent["effects"])
        finally:
            core.destroy(session)
            wait_for(lambda: not owned_processes(token))

    def test_clicks_report_whether_a_toggle_changed(self):
        self.page.write_text(
            "<title>Toggles</title>"
            '<label>Ephemeral <input id="locked" type="checkbox" '
            'onclick="return false"></label>'
            '<button id="sw" role="switch" aria-checked="false" onclick="'
            "this.setAttribute('aria-checked', String(this.getAttribute("
            "'aria-checked') !== 'true'))\">Reusable</button>"
            '<button id="plain">Plain</button>'
        )
        self.browser("start", url=self.page.as_uri())
        self.assertTrue(self.browser("wait", selector="#sw", timeout=20)["satisfied"])
        # A delivered label click that the page ignores: visibly unchanged.
        ignored = self.browser("click", text="Ephemeral")
        self.assertTrue(ignored["delivered"])
        self.assertEqual(
            ignored["toggle"], {"before": "false", "after": "false", "changed": False}
        )
        switched = self.browser("click", selector="#sw")
        self.assertEqual(
            switched["toggle"], {"before": "false", "after": "true", "changed": True}
        )
        self.assertNotIn("toggle", self.browser("click", selector="#plain"))

    def test_activity_counts_stopped_batches_and_waits(self):
        self.browser("start", url=self.page.as_uri())
        stopped = self.browser(
            "steps",
            steps=[
                {"action": "wait", "selector": "#fullname", "timeout": 20},
                {"action": "wait", "seconds": 0.2},
                {"action": "click", "text": "Save"},
            ],
        )
        self.assertEqual(stopped["stopped"]["step"], 2, stopped)
        summary = core.activity(self.session)
        self.assertEqual(summary["browser_batches"], 1)
        self.assertEqual(summary["browser_stops_by_reason"], {"ambiguous": 1})
        self.assertEqual(summary["browser_waits_fixed"], 1)
        self.assertEqual(summary["browser_waits_for_condition"], 1)
        self.assertEqual(summary["browser_fixed_wait_seconds"], 0.2)

    def test_an_action_waits_for_a_firefox_that_is_still_starting(self):
        # From a cold disk Firefox has needed more than the 30 s that start waits.
        slow = self.root / "bin" / "firefox"
        slow.parent.mkdir()
        slow.write_text(f'#!/bin/sh\nsleep 33\nexec {shutil.which("firefox")} "$@"\n')
        slow.chmod(0o700)
        path = f"{slow.parent}{os.pathsep}{os.environ['PATH']}"
        with mock.patch.dict(os.environ, {"PATH": path}):
            session = core.create()["session"]
        try:
            request = functools.partial(core.request, session, "browser")
            started = request(action="start", url=self.page.as_uri())
            self.assertTrue(started["uncertain"], started)
            waited = request(action="wait", selector="#fullname", timeout=20)
            self.assertTrue(waited["satisfied"], waited)
            applications = core.request(session, "status")["applications"]
            self.assertEqual(len(applications), 1)
            self.assertIn("still starting", started["error"])
        finally:
            token = core.manifest(session)["token"]
            core.destroy(session)
            wait_for(lambda: not owned_processes(token))

    def test_start_as_a_named_controller(self):
        # MCP clients name a controller; the request takes the lease, and the
        # Firefox launch inside start (and inside steps) must run as its holder.
        started = core.request(
            self.session,
            "browser",
            "mcp-test",
            action="steps",
            steps=[
                {"action": "start", "url": self.page.as_uri()},
                {"action": "wait", "selector": "#fullname", "timeout": 20},
                {"action": "fill", "text": "Full name", "value": "Ada"},
            ],
        )
        self.assertIsNone(started["stopped"], started)
        self.assertEqual(started["results"][2]["now"]["value"], "Ada")
        self.assertEqual(
            core.request(self.session, "control")["lease"]["holder"], "mcp-test"
        )
        with self.assertRaisesRegex(core.DesktopError, "LeaseHeld"):
            self.browser("fill", text="Full name", value="Grace")

    def test_closed_target_requires_explicit_rebinding(self):
        started = self.browser("start", url=self.page.as_uri())
        first = started["tabs"][0]["context"]
        self.browser("wait", selector="#fullname", timeout=20)
        second = self.browser("open", url=self.page.as_uri(), new_tab=True)["context"]
        self.assertNotEqual(first, second)
        self.browser("close", context=second)
        self.assertEqual(self.browser("tabs")["tabs"][0]["context"], first)
        for selection in ({}, {"context": second}):
            with self.assertRaisesRegex(core.DesktopError, "target_lost"):
                self.browser("fill", selector="#fullname", value="wrong", **selection)
        # Explicit selection recovers; no rejected action reached the other tab.
        self.assertEqual(
            self.browser("find", selector="#fullname", context=first)["items"][0][
                "value"
            ],
            "",
        )
        self.assertEqual(
            self.browser("fill", selector="#fullname", value="Ada")["now"]["value"],
            "Ada",
        )
        self.browser("open", url="about:blank", new_tab=True)
        self.browser("close")
        # Creating a new tab is explicit and needs no surviving prior target.
        self.assertEqual(
            self.browser("open", url="about:blank", new_tab=True)["url"], "about:blank"
        )

    def test_tab_closed_outside_the_bridge_does_not_retarget(self):
        first = self.browser("start", url=self.page.as_uri())["tabs"][0]["context"]
        self.browser("wait", selector="#fullname", timeout=20)
        second = self.browser("open", url=self.page.as_uri(), new_tab=True)["context"]
        # Close the foreground tab via actual input to this private desktop,
        # independently of the bridge's own close action.
        core.request(self.session, "screenshot")
        core.request(self.session, "key", key="w", modifiers=["ctrl"])
        wait_for(
            lambda: all(t["context"] != second for t in self.browser("tabs")["tabs"])
        )
        with self.assertRaisesRegex(core.DesktopError, "target_lost"):
            self.browser("fill", selector="#fullname", value="wrong")
        self.assertEqual(
            self.browser("find", selector="#fullname", context=first)["items"][0][
                "value"
            ],
            "",
        )

    def test_attaches_to_a_firefox_started_with_the_port(self):
        launched = core.request(
            self.session,
            "launch",
            argv=["firefox", "--remote-debugging-port=0", self.page.as_uri()],
        )
        wait_for(
            lambda: "WebDriver BiDi listening" in Path(launched["logs"]).read_text(),
            timeout=30,
        )
        # Any action attaches; "start" is not needed for it.
        tabs = self.browser("tabs")
        self.assertEqual(tabs["tabs"][0]["url"], self.page.as_uri())
        started = self.browser("start")
        self.assertEqual(started["tabs"][0]["url"], self.page.as_uri())
        self.assertEqual(len(core.request(self.session, "status")["applications"]), 1)

    def launch_bridged_firefox(self):
        launched = core.request(
            self.session,
            "launch",
            argv=["firefox", "--remote-debugging-port=0", self.page.as_uri()],
        )
        log = Path(launched["logs"])
        wait_for(lambda: BIDI_LISTENING.search(log.read_text()), timeout=30)
        return BIDI_LISTENING.search(log.read_text()).group(1)

    def test_reconnects_once_firefox_lets_go_of_an_old_connection(self):
        # Another client holds Firefox's only BiDi session, as a dropped
        # connection does until Firefox notices; it lets go after 2 s.
        holder = bidi.Browser(self.launch_bridged_firefox())
        threading.Timer(2, holder.close).start()
        tabs = self.browser("tabs")
        self.assertEqual(tabs["tabs"][0]["url"], self.page.as_uri())

    def test_start_restarts_a_firefox_that_holds_an_old_connection(self):
        holder = bidi.Browser(self.launch_bridged_firefox())
        try:
            with self.assertRaisesRegex(core.DesktopError, 'action "start"'):
                self.browser("tabs")
            started = self.browser("start", url=self.page.as_uri())
            self.assertIn("restarted", started)
            self.assertEqual(self.browser("tabs")["tabs"][0]["url"], self.page.as_uri())
            self.assertEqual(
                len(
                    [
                        a
                        for a in core.request(self.session, "status")["applications"]
                        if a["exit_code"] is None
                    ]
                ),
                1,
            )
        finally:
            holder.socket.close()

    def test_selector_and_text_narrow_each_other(self):
        self.browser("start", url=self.page.as_uri())
        found = self.browser("find", selector="button", text="draft")
        self.assertEqual(found["count"], 1)
        self.assertEqual(found["items"][0]["text"], "Save draft")
        with self.assertRaisesRegex(core.DesktopError, "'button' with text 'Save'"):
            self.browser("click", selector="button", text="Save")

    def test_a_scroll_of_no_notches_is_refused(self):
        with self.assertRaisesRegex(core.DesktopError, "needs dy"):
            core.request(self.session, "scroll", x=10, y=10)

    def test_an_off_screen_checkbox_is_clicked_through_its_label(self):
        page = self.root / "hidden.html"
        page.write_text(
            '<!doctype html><meta charset="utf-8"><title>Hidden</title>'
            '<p><label for="hid">Notify me</label>'
            '<input id="hid" type="checkbox" style="position:absolute;left:-5000px">'
            '<input id="lost" type="checkbox" style="position:absolute;left:-5000px">'
        )
        self.browser("start", url=page.as_uri())
        clicked = self.browser("click", selector="#hid")
        self.assertIn("via_label", clicked)
        self.assertTrue(clicked["toggle"]["changed"])
        with self.assertRaisesRegex(core.DesktopError, "off-screen.*nothing was"):
            self.browser("click", selector="#lost")
        state = self.browser("find", selector="#lost")["items"][0]
        self.assertFalse(state.get("checked"))

    def test_clicks_on_a_page_that_scrolls_smoothly(self):
        # The page animates scrollIntoView, so right after it an element far down
        # was still outside the viewport and refused as off-screen.
        page = self.root / "smooth.html"
        page.write_text(
            '<!doctype html><meta charset="utf-8"><title>Smooth</title>'
            "<style>html{scroll-behavior:smooth}</style>"
            '<div style="height:6000px"></div>'
            '<button id="low" onclick="out.textContent += \'low \'">Low</button>'
            '<div style="height:6000px"></div>'
            '<input id="field"><p id="out"></p>'
        )
        self.browser("start", url=page.as_uri())
        self.browser("click", selector="#low")
        self.browser("fill", selector="#field", value="typed")
        self.browser("click", selector="#low")
        self.assertEqual(self.browser("text", selector="#out")["text"], "low low")
        field = self.browser("find", selector="#field")["items"][0]
        self.assertEqual(field["value"], "typed")
        # Typing makes the page scroll back to the caret, which could carry the
        # button away again before the click: about one click in 15 was lost.
        for _ in range(40):
            self.browser("fill", selector="#field", value="typed")
            self.browser("click", selector="#low")
        text = self.browser("text", selector="#out")["text"]
        self.assertEqual(text.split().count("low"), 42)

    def test_find_and_wait_hide_a_generated_token(self):
        # The 2026-11-20 field report: a find over a token dialog returned the
        # token. Its text is hidden, the dialog names the cover of a refused
        # click, and send still takes the selector directly. A fake token.
        planted = "tskey-" + "api-kFAKE0CNTRL-FAKE0123456789abcdefFAKE0123456789xy"
        self.page.write_text(
            '<!doctype html><meta charset="utf-8"><title>Keys</title>'
            '<button id="behind" style="position:absolute;left:100px;top:100px;'
            'width:200px;height:200px">Behind</button>'
            '<div id="key" role="dialog" aria-label="New API key" '
            'style="position:fixed;inset:0;background:#fff">'
            f"<p>Your key, shown once: <code>{planted}</code></p>"
            f'<input id="field" readonly value="{planted}">'
            '<button id="later">Remind me later</button></div>'
        )
        self.browser("start", url=self.page.as_uri())
        replies = [self.browser("wait", selector="[role=dialog] code", timeout=20)]
        self.assertTrue(replies[0]["satisfied"])
        replies.append(
            self.browser("find", selector="[role=dialog] code, [role=dialog] input, p")
        )
        items = replies[1]["items"]
        self.assertEqual(replies[1]["count"], 3)
        self.assertEqual(
            items[0]["text"],
            f"Your key, shown once: <hidden: looks "
            f"like a secret, {len(planted)} chars; use send>",
        )
        self.assertEqual([i["hidden"] for i in items], [["text"], ["text"], ["value"]])
        self.assertEqual(self.browser("find", text="Remind me later")["count"], 1)
        with self.assertRaises(core.DesktopError) as refused:
            self.browser("click", selector="#behind")
        replies.append(str(refused.exception))
        self.assertIn(
            'under div#key[role=dialog] ("New API key") "Your key, shown once:',
            replies[-1],
        )
        replies.append(
            self.browser("steps", steps=[{"action": "find", "selector": "code"}])
        )
        sent = self.browser("send", selector="[role=dialog] code", to_file="key.txt")
        replies.append(sent)
        self.assertEqual(sent["bytes"], len(planted))
        for reply in replies:
            self.assertNotIn(planted[10:30], json.dumps(reply))

    def test_find_items_carry_classes_and_a_unique_selector(self):
        rows = "".join(
            f'<tr><td>{n}</td><td><button class="btn btn-small edit">Edit</button>'
            "</td></tr>"
            for n in ("alice", "bob")
        )
        self.page.write_text(
            f'<title>Rows</title><div id="admin"><table>{rows}</table></div>'
            '<button id="go" class="primary">Go</button>'
        )
        self.browser("start", url=self.page.as_uri())
        self.assertTrue(self.browser("wait", selector="#go", timeout=20)["satisfied"])
        found = self.browser("find", text="Edit")
        self.assertEqual(found["count"], 2)
        selectors = [item["selector"] for item in found["items"]]
        self.assertEqual(found["items"][0]["class"], "btn btn-small edit")
        self.assertEqual(len(set(selectors)), 2)
        self.assertTrue(all(s.startswith("#admin > ") for s in selectors), selectors)
        # Each selector picks exactly its own element.
        clicked = self.browser("click", selector=selectors[1])
        self.assertTrue(clicked["delivered"])
        self.assertEqual(self.browser("find", text="Go")["items"][0]["selector"], "#go")

    def test_steps_and_targets_within_a_row(self):
        rows = "".join(
            f"<tr><td>{n}</td><td><button onclick=\"document.title='{n}'\">Edit"
            "</button></td></tr>"
            for n in ("alice", "mallory", "bob")
        )
        table = self.root / "table.html"
        table.write_text(
            '<!doctype html><meta charset="utf-8"><title>Users</title>'
            '<p><input id="u"> <button onclick="document.body.dataset.in=u.value;'
            "document.title='Signed in'\">Sign in</button></p>"
            f"<table>{rows}</table>"
        )
        self.browser("start", url=table.as_uri())
        result = self.browser(
            "steps",
            steps=[
                {"action": "wait", "selector": "#u", "timeout": 20},
                {"action": "fill", "selector": "#u", "value": "admin"},
                {"action": "click", "text": "Sign in"},
                {"action": "click", "text": "Edit", "within": "mallory"},
                {"action": "click", "text": "Edit"},
                {"action": "fill", "selector": "#u", "value": "never"},
            ],
        )
        self.assertEqual(result["completed"], 4, result)
        self.assertIn("3 elements match", result["stopped"]["reason"])
        self.assertEqual(self.browser("tabs")["tabs"][0]["title"], "mallory")
        self.assertEqual(
            self.browser("find", selector="#u")["items"][0]["value"], "admin"
        )
        waited = self.browser(
            "steps", steps=[{"action": "wait", "text": "nobody", "timeout": 0.3}]
        )
        self.assertEqual(waited["stopped"]["reason"], "wait not satisfied")
        # seconds pauses as in desktop_actions, alone or before a condition.
        started = time.monotonic()
        paused = self.browser(
            "steps",
            steps=[
                {"action": "wait", "seconds": 0.5},
                {"action": "wait", "seconds": 0.2, "selector": "#u"},
            ],
        )
        self.assertIsNone(paused["stopped"], paused)
        self.assertGreaterEqual(time.monotonic() - started, 0.7)
        self.assertEqual(paused["results"][0], {"satisfied": True, "waited": 0.5})
        # Neither a target nor a pause: until the page settles.
        self.assertTrue(self.browser("wait")["settled"])


if __name__ == "__main__":
    unittest.main()
