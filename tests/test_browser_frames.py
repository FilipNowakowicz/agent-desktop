"""Browser bridge in iframes: same-origin and cross-origin frames (real Firefox).

The page is served from 127.0.0.1 and embeds the same form from 127.0.0.1 (same
origin), from localhost (another origin) and once more hidden. find, fill,
click, text, send and the covered check must reach the shown frames, say which
frame a match is in, and refuse a match that two frames share.
"""

import http.server
import json
import os
import shutil
import tempfile
import threading
import unittest
from pathlib import Path

from test_runtime import keep_logs, wait_for

from agent_desktop import core
from agent_desktop.worker import owned_processes

# A fake token: find must hide it in a frame as on the page itself.
PLANTED = "tskey-" + "api-kFAKE0CNTRL-FAKE0123456789abcdefFAKE0123456789xy"

FORM = (
    '<!doctype html><meta charset="utf-8"><title>Checkout</title>'
    "<style>body{margin:0;font:16px sans-serif}</style>"
    '<p><label>Card number <input id="card"></label></p>'
    '<button id="pay" onclick="out.textContent=\'paid:\'+card.value">Pay</button>'
    f'<p id="out">unpaid</p><code id="key">{PLANTED}</code>'
)


def outer(other, overlay=False):
    cover = (
        '<div id="modal" role="dialog" aria-label="Cookies" style="position:fixed;'
        'inset:0;background:#0006"><button onclick="modal.remove()">Accept'
        "</button></div>"
        if overlay
        else ""
    )
    return (
        '<!doctype html><meta charset="utf-8"><title>Shop</title><h1>Shop</h1>'
        '<iframe id="same" src="/form" style="width:420px;height:180px"></iframe>'
        f'<iframe id="cross" src="http://localhost:{other}/form?token=abc" '
        'style="width:420px;height:180px"></iframe>'
        '<iframe id="hidden" src="/form" style="display:none"></iframe>' + cover
    )


class Site(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        other = self.server.other
        if self.path.startswith("/form"):
            body = FORM
        else:
            body = outer(other, overlay=self.path.startswith("/covered"))
        data = body.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_):
        pass


@unittest.skipUnless(
    all(shutil.which(t) for t in ("labwc", "grim", "dbus-daemon", "firefox")),
    "desktop tools or Firefox unavailable",
)
class FrameTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="desktop-frames-")
        self.root = Path(self.temporary.name)
        self.previous = {
            k: os.environ.get(k) for k in ("AGENT_DESKTOP_STATE_DIR", "XDG_RUNTIME_DIR")
        }
        (self.root / "runtime").mkdir(mode=0o700)
        os.environ["AGENT_DESKTOP_STATE_DIR"] = str(self.root / "state")
        os.environ["XDG_RUNTIME_DIR"] = str(self.root / "runtime")
        self.servers = [
            http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site) for _ in range(2)
        ]
        self.servers[0].other = self.servers[1].server_address[1]
        self.servers[1].other = self.servers[0].server_address[1]
        for server in self.servers:
            threading.Thread(target=server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.servers[0].server_address[1]}"
        self.session = core.create()["session"]
        self.token = core.manifest(self.session)["token"]

    def tearDown(self):
        keep_logs(self, self.root, self.session)
        core.destroy(self.session)
        wait_for(lambda: not owned_processes(self.token))
        for server in self.servers:
            server.shutdown()
            server.server_close()
        for key, value in self.previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.temporary.cleanup()

    def browser(self, action, **arguments):
        return core.request(self.session, "browser", action=action, **arguments)

    def start(self, path="/"):
        self.browser("start", url=self.url + path)
        waited = self.browser("wait", selector="#card", timeout=20)
        self.assertTrue(waited["satisfied"], waited)
        wait_for(lambda: self.browser("find", selector="#card")["count"] == 2)

    def frames(self):
        """{"same": name, "cross": name} from the frame_url of each #card."""
        names = {}
        for item in self.browser("find", selector="#card")["items"]:
            origin = "cross" if "//localhost:" in item["frame_url"] else "same"
            names[origin] = item["frame"]
        return names

    def test_find_fill_and_click_reach_same_and_cross_origin_frames(self):
        self.start()
        found = self.browser("find", selector="#card")
        # Two shown frames; the hidden one is not searched.
        self.assertEqual(found["count"], 2, found)
        self.assertEqual([i["selector"] for i in found["items"]], ["#card", "#card"])
        self.assertTrue(all(i["frame"].startswith("f") for i in found["items"]))
        # The frame url never carries its query (it can hold a token).
        self.assertTrue(all("?" not in i["frame_url"] for i in found["items"]))
        names = self.frames()
        self.assertEqual(len(set(names.values())), 2, names)

        # The same selector in two frames is ambiguous: nothing is typed.
        with self.assertRaises(core.DesktopError) as ambiguous:
            self.browser("fill", selector="#card", value="9999")
        message = str(ambiguous.exception)
        self.assertIn("2 elements match", message)
        self.assertIn(names["same"], message)
        self.assertIn(names["cross"], message)
        self.assertIn("give frame", message)

        for origin, number in (("cross", "4242"), ("same", "5555")):
            frame = names[origin]
            filled = self.browser("fill", selector="#card", value=number, frame=frame)
            self.assertTrue(filled["delivered"])
            self.assertEqual(filled["frame"], frame)
            self.assertEqual(filled["now"]["value"], number)
            # The reply's page is the tab's, not the frame's.
            self.assertEqual(filled["title"], "Shop")
            clicked = self.browser("click", text="Pay", frame=frame)
            self.assertTrue(clicked["delivered"])
            read = self.browser("text", selector="#out", frame=frame)
            self.assertEqual(read["text"], f"paid:{number}")
            self.assertEqual(read["frame"], frame)

        # Steps take frame too, and a frame name stays the same frame.
        result = self.browser(
            "steps",
            steps=[
                {"action": "fill", "selector": "#card", "value": "1", "frame": "top"},
            ],
        )
        self.assertIn("No visible element", result["stopped"]["reason"])
        result = self.browser(
            "steps",
            steps=[
                {
                    "action": "fill",
                    "selector": "#card",
                    "value": "77",
                    "frame": names["cross"],
                },
                {"action": "click", "text": "Pay", "frame": names["cross"]},
                {"action": "wait", "text": "paid:77"},
            ],
        )
        self.assertIsNone(result["stopped"], result)
        with self.assertRaisesRegex(core.DesktopError, "No frame 'f99'"):
            self.browser("find", selector="#card", frame="f99")

        # The whole page's text lists each frame's after the page's own.
        page = self.browser("text")
        self.assertEqual(page["text"].strip(), "Shop")
        self.assertEqual(
            sorted(f["frame"] for f in page["frames"]), sorted(names.values())
        )
        self.assertIn("paid:77", json.dumps(page["frames"]))

    def test_a_secret_in_a_frame_is_hidden_and_sent(self):
        self.start()
        names = self.frames()
        found = self.browser("find", selector="#key")
        self.assertEqual(found["count"], 2)
        self.assertNotIn(PLANTED[10:30], json.dumps(found))
        self.assertEqual([i["hidden"] for i in found["items"]], [["text"], ["text"]])
        # Two matches: send refuses without listing them.
        with self.assertRaises(core.DesktopError) as refused:
            self.browser("send", selector="#key", to_file=str(self.root / "k1"))
        self.assertIn("2 visible elements match", str(refused.exception))
        self.assertNotIn(PLANTED[10:30], str(refused.exception))
        sent = self.browser(
            "send",
            selector="#key",
            frame=names["cross"],
            to_file=str(self.root / "key.txt"),
        )
        self.assertEqual(sent["bytes"], len(PLANTED))
        self.assertNotIn(PLANTED[10:30], json.dumps(sent))
        self.assertEqual((self.root / "key.txt").read_text(), PLANTED)

    def test_a_dialog_over_the_frame_covers_its_fields(self):
        self.start("/covered")
        names = self.frames()
        for origin in ("same", "cross"):
            with self.assertRaisesRegex(
                core.DesktopError, r'covered: .*div#modal\[role=dialog\] \("Cookies"\)'
            ):
                self.browser("fill", selector="#card", value="1", frame=names[origin])
        self.assertEqual(
            self.browser("text", selector="#out", frame=names["cross"])["text"],
            "unpaid",
        )
        self.browser("click", text="Accept")
        filled = self.browser(
            "fill", selector="#card", value="31", frame=names["cross"]
        )
        self.assertEqual(filled["now"]["value"], "31")


if __name__ == "__main__":
    unittest.main()
