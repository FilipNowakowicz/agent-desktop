"""Browser downloads return a receipt instead of leaving agents to poll Downloads."""

import errno
import functools
import hashlib
import http.server
import json
import os
import resource
import shutil
import stat
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from agent_desktop import core
from agent_desktop.browser import Browser, Interrupted
from agent_desktop.worker import (
    CutOff,
    HumanControl,
    Worker,
    completeness,
    owned_processes,
    pdf_name,
)

BODY = b"%PDF-1.4\n" + bytes(range(256)) * 400


def fixture_pdf(padding=b""):
    """A one-page PDF that pdf.js can show, with every byte value in a stream
    and bytes after %%EOF, so a re-encoded copy would not match its digest."""
    text = b"BT /F1 24 Tf 20 100 Td (Fixture page) Tj ET"
    blob = bytes(range(256)) * 64 + padding
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(text), text),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(blob), blob),
    ]
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        xref,
    )
    return bytes(out) + b"% trailing bytes \x00\xff\n"


PDF = fixture_pdf()
# Over two PDF_CHUNKs, so it crosses the bridge in three pieces.
BIG_PDF = fixture_pdf(os.urandom(13 * 1024 * 1024))


def fake_worker(home, on_navigate, url="https://site.test/course"):
    """A worker whose Firefox 'downloads' by running on_navigate(Downloads)."""
    worker = Worker.__new__(Worker)
    worker.info = {"mode": "headless"}
    worker.env = {"HOME": str(home)}
    worker.effects = None
    worker.agent_tabs = set()
    worker.threads = []
    page = {"url": url, "title": "Course", "ready": "complete"}

    def call(script, arguments, context):
        if "readyState" in script:
            return {"type": "string", "value": page["ready"]}
        return {
            "type": "string",
            "value": json.dumps({"url": page["url"], "title": page["title"]}),
        }

    def command(method, params, timeout=30):
        if method == "browsingContext.navigate":
            thread = threading.Thread(
                target=on_navigate, args=(home / "Downloads", page), daemon=True
            )
            worker.threads.append(thread)
            thread.start()
        return {}

    bridge = mock.Mock()
    bridge.documents = {}
    bridge.download_events = False  # as in an older Firefox
    bridge.target.return_value = "context"
    bridge.call.side_effect = call
    bridge.command.side_effect = command
    worker.browser = (bridge, lambda: None)
    worker.attach_browser = mock.Mock(return_value=True)
    return worker


def like_firefox(name, chunks=4, delay=0.3):
    """Write NAME (empty) and NAME.part, grow the part, then rename it."""

    def run(folder, page):
        (folder / name).write_bytes(b"")
        part = folder / f"{name}.part"
        size = len(BODY) // chunks
        with open(part, "wb") as file:
            for index in range(chunks):
                file.write(
                    BODY[
                        index * size : (index + 1) * size
                        if index < chunks - 1
                        else None
                    ]
                )
                file.flush()
                time.sleep(delay)
        os.replace(part, folder / name)

    return run


def response(protocol="http/1.0", **headers):
    """A BiDi network.ResponseData with these headers (_ for -)."""
    return {
        "protocol": protocol,
        "headers": [
            {
                "name": name.replace("_", "-"),
                "value": {"type": "string", "value": str(value)},
            }
            for name, value in headers.items()
        ],
    }


class CompletenessTests(unittest.TestCase):
    def test_a_declared_length_is_compared(self):
        self.assertIsNone(completeness(response(Content_Length=100), 100))
        with self.assertRaisesRegex(CutOff, "60 of 100 bytes"):
            completeness(response(Content_Length=100), 60)

    def test_a_compressed_length_is_not_the_files(self):
        packed = response(Content_Length=100, Content_Encoding="gzip")
        self.assertIsNone(completeness({**packed, "bodySize": 100}, 5000))
        with self.assertRaises(CutOff):
            completeness({**packed, "bodySize": 60}, 5000)
        cached = {**packed, "bodySize": 0, "fromCache": True}
        self.assertIsNone(completeness(cached, 5000))

    def test_an_end_by_closing_is_unknown(self):
        self.assertIn("gave no length", completeness(response(), 100))
        self.assertIn("gave no length", completeness(response("http/1.1"), 100))
        self.assertIn("did not report", completeness(None, 100))
        # Chunks and HTTP/2 mark their end, and Firefox checks it.
        chunked = response("http/1.1", Transfer_Encoding="chunked")
        self.assertIsNone(completeness(chunked, 100))
        self.assertIsNone(completeness(response("h2"), 100))


class DownloadEventTests(unittest.TestCase):
    def test_only_a_download_begun_since_and_not_in_another_tab_is_taken(self):
        frame = {"context": "frame", "children": []}
        tree = [
            {"context": "tab", "children": [frame]},
            {"context": "other", "children": [{**frame, "context": "its frame"}]},
        ]
        bridge = Browser.__new__(Browser)
        bridge.documents, bridge.downloads = {}, {}
        bridge.command = lambda method, params: {"contexts": tree}

        def event(name, context, navigation, **params):
            bridge.download_event(
                {
                    "method": f"browsingContext.{name}",
                    "params": {"context": context, "navigation": navigation, **params},
                }
            )

        event("downloadWillBegin", "tab", "earlier")
        bridge.forget_downloads("tab")
        done = {"status": "complete", "filepath": "/x"}
        event("downloadEnd", "tab", "earlier", **done)
        event("downloadWillBegin", "other", "theirs")
        event("downloadWillBegin", "its frame", "theirs too")
        self.assertIsNone(bridge.download_of("asked"))
        event("downloadWillBegin", "frame", "started")
        event("downloadEnd", "frame", "started", **done)
        self.assertEqual(bridge.download_of("asked")["navigation"], "started")
        event("downloadWillBegin", "tab", "asked")
        self.assertEqual(bridge.download_of("asked")["navigation"], "asked")


class DownloadTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        (self.home / "Downloads").mkdir()
        (self.home / "Downloads" / "older.pdf").write_bytes(b"old")

    def download(self, worker, **request):
        return worker.browser_request(
            {"action": "download", "url": "https://site.test/f?token=SIGNED", **request}
        )

    def test_waits_for_the_part_file_and_returns_a_receipt(self):
        worker = fake_worker(self.home, like_firefox("notes.pdf"))
        receipt = self.download(worker)
        self.assertTrue(receipt["downloaded"])
        self.assertEqual(receipt["name"], "notes.pdf")
        self.assertEqual(receipt["bytes"], len(BODY))
        self.assertEqual(receipt["sha256"], hashlib.sha256(BODY).hexdigest())
        self.assertEqual(Path(receipt["file"]).read_bytes(), BODY)
        self.assertNotIn("SIGNED", json.dumps(receipt))

    def test_moves_the_file_to_a_private_destination(self):
        worker = fake_worker(self.home, like_firefox("notes.pdf", chunks=1))
        receipt = self.download(worker, to_file="course/week1/notes.pdf")
        target = self.home / "course/week1/notes.pdf"
        self.assertEqual(receipt["file"], str(target))
        self.assertEqual(target.read_bytes(), BODY)
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)
        self.assertFalse((self.home / "Downloads/notes.pdf").exists())
        with self.assertRaisesRegex(ValueError, "exists; pass overwrite"):
            self.download(worker, to_file="course/week1/notes.pdf")

    def test_a_file_that_appears_meanwhile_is_kept(self):
        target = self.home / "report.pdf"

        def run(folder, page):
            target.write_text("the person's work")
            like_firefox("notes.pdf")(folder, page)

        with self.assertRaisesRegex(ValueError, "exists; pass overwrite"):
            self.download(fake_worker(self.home, run), to_file=str(target))
        self.assertEqual(target.read_text(), "the person's work")
        # The download is not lost either.
        self.assertEqual((self.home / "Downloads/notes.pdf").read_bytes(), BODY)

    def test_a_folder_is_not_a_destination(self):
        folder = self.home / "course"
        folder.mkdir(mode=0o755)
        mode = folder.stat().st_mode
        with self.assertRaisesRegex(ValueError, "is a folder"):
            self.download(
                fake_worker(self.home, like_firefox("notes.pdf")),
                to_file="course",
                overwrite=True,
            )
        self.assertEqual(folder.stat().st_mode, mode)
        self.assertEqual(os.listdir(folder), [])

    def test_a_copy_that_does_not_fit_keeps_the_old_file(self):
        target = self.home / "out" / "notes.pdf"
        target.parent.mkdir()
        target.write_text("last week's notes")
        real = {"rename": os.rename, "replace": os.replace}

        def across(name):
            # The destination is on another filesystem, which is nearly full.
            def run(source, destination, **kwargs):
                if Path(source).parent != Path(destination).parent:
                    resource.setrlimit(resource.RLIMIT_FSIZE, (1000, limit[1]))
                    raise OSError(errno.EXDEV, "Invalid cross-device link")
                return real[name](source, destination, **kwargs)

            return mock.patch(f"os.{name}", run)

        limit = resource.getrlimit(resource.RLIMIT_FSIZE)
        try:
            with across("rename"), across("replace"):
                with self.assertRaisesRegex(ValueError, "too large"):
                    self.download(
                        fake_worker(self.home, like_firefox("notes.pdf")),
                        to_file=str(target),
                        overwrite=True,
                    )
        finally:
            resource.setrlimit(resource.RLIMIT_FSIZE, limit)
        self.assertEqual(target.read_bytes(), b"last week's notes")
        self.assertEqual(os.listdir(target.parent), ["notes.pdf"])
        self.assertEqual((self.home / "Downloads/notes.pdf").read_bytes(), BODY)

    def test_a_cut_off_transfer_is_not_a_download(self):
        target = self.home / "notes.pdf"
        target.write_text("last week's notes")

        def run(folder, page):
            like_firefox("notes.pdf", chunks=1)(folder, page)
            worker.browser[0].documents["context"] = answer

        worker = fake_worker(self.home, run)
        answer = response(Content_Length=len(BODY) + 1)
        with self.assertRaisesRegex(ValueError, "cut off: .*Downloads/notes.pdf"):
            self.download(worker, to_file=str(target), overwrite=True)
        self.assertEqual(target.read_text(), "last week's notes")
        (self.home / "Downloads/notes.pdf").unlink()
        answer = response()
        self.assertIn("gave no length", self.download(worker)["completeness"])
        (self.home / "Downloads/notes.pdf").unlink()
        answer = response(Content_Length=len(BODY))
        self.assertNotIn("completeness", self.download(worker))

    def test_a_page_instead_of_a_download_is_reported(self):
        def login(folder, page):
            page.update(url="https://login.test/sso?state=SECRET", title="Sign in")

        worker = fake_worker(self.home, login)
        with self.assertRaisesRegex(ValueError, "opened a page instead") as refused:
            self.download(worker, timeout=30)
        self.assertIn("'Sign in' at https://login.test/sso)", str(refused.exception))
        self.assertNotIn("SECRET", str(refused.exception))

    def test_a_slow_download_is_not_reported_as_finished(self):
        worker = fake_worker(self.home, like_firefox("big.pdf", chunks=20, delay=0.5))
        with self.assertRaisesRegex(ValueError, "Still downloading .* Do not start it"):
            self.download(worker, timeout=2)
        for thread in worker.threads:
            thread.join()

    def test_an_earlier_download_that_ends_meanwhile_is_not_this_one(self):
        def late(folder, page):
            time.sleep(2.5)  # its answer comes after the first file is complete
            like_firefox("second.pdf")(folder, page)

        first = like_firefox("first.pdf", chunks=4, delay=0.5)
        runs = iter((first, late))
        worker = fake_worker(self.home, lambda *a: next(runs)(*a))
        with self.assertRaisesRegex(ValueError, "Still downloading"):
            self.download(worker, timeout=1)
        receipt = self.download(worker, to_file="~/wanted.pdf")
        self.assertEqual(receipt["name"], "second.pdf")
        self.assertTrue((self.home / "Downloads/first.pdf").exists())
        for thread in worker.threads:
            thread.join()

    def test_host_sessions_and_bad_arguments_are_refused(self):
        worker = fake_worker(self.home, like_firefox("x.pdf"))
        for request, message in (
            ({"url": "file:///etc/passwd"}, "http"),
            ({"timeout": 0}, "timeout"),
            ({"timeout": 601}, "timeout"),
        ):
            with self.assertRaisesRegex(ValueError, message):
                worker.browser_request(
                    {"action": "download", "url": "https://site.test/x", **request}
                )
        worker.info = {"mode": "host"}
        with self.assertRaisesRegex(ValueError, "private sessions"):
            self.download(worker)

    def test_a_person_taking_control_stops_reading_a_pdf(self):
        worker = fake_worker(self.home, None)
        bridge = worker.browser[0]
        bridge.command.side_effect = Interrupted("script.callFunction")
        with self.assertRaisesRegex(HumanControl, "PDF was not saved"):
            worker.browser_pdf(
                bridge, "context", None, self.home, time.monotonic(), 5, None
            )
        self.assertIs(
            bridge.command.call_args.kwargs["interrupt"].__func__, Worker.interrupted
        )

    def test_without_a_url_only_a_shown_pdf_is_saved(self):
        worker = fake_worker(self.home, like_firefox("x.pdf"))
        with self.assertRaisesRegex(ValueError, "this tab shows no PDF"):
            worker.browser_request({"action": "download"})
        self.assertEqual(sorted(os.listdir(self.home / "Downloads")), ["older.pdf"])

    def test_budget_covers_the_timeout(self):
        self.assertGreater(
            core.request_budget("browser", {"action": "download", "timeout": 500}), 500
        )


BLOB_PAGE = b"""<title>Blob</title><p id=state>loading</p><a id=blob>Open blob</a>
<script>
fetch("/doc.pdf").then(r => r.blob()).then(b => {
  document.getElementById("blob").href = URL.createObjectURL(b);
  document.getElementById("state").textContent = "ready";
});
</script>"""
# Pages that start the download themselves, as "your download will begin shortly".
STARTERS = {
    "script": b"<script>setTimeout(() => location = '/notes.bin', 500)</script>",
    "refresh": b"<meta http-equiv=refresh content='1;url=/notes.bin'>",
    "frame": b"<iframe src=/notes.bin></iframe>",
    # A blob is not requested: the page's own length says nothing about it.
    "blob": b"<a download=notes.bin></a><script>const a = "
    b"document.querySelector('a'); a.href = URL.createObjectURL(new Blob(['notes']));"
    b"setTimeout(() => a.click(), 500)</script>" + b" " * 1000,
}
FORM_PAGE = b"""<title>Report</title><form method=post action=/report>
<input name=month value=11><button>Make report</button></form>"""


class Files(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith("/login"):
            self.reply(b"<title>Signed in</title><p>Signed in</p>", "text/html")
        elif self.path.startswith("/doc.pdf"):
            if "sid=ok" not in (self.headers.get("Cookie") or ""):
                self.reply(b"<title>Forbidden</title><p>Sign in</p>", "text/html", 403)
            else:
                self.reply(PDF, "application/pdf")
        elif self.path.startswith("/big.pdf"):
            self.reply(BIG_PDF, "application/pdf")
        elif self.path.startswith("/moved-"):
            # A redirect whose own body is longer than the file it leads to.
            self.send_response(302)
            self.send_header("Location", f"/raw-{self.path[7:]}")
            self.send_header("Content-Length", str(len(BODY) * 2))
            http.server.BaseHTTPRequestHandler.end_headers(self)
            self.wfile.write(b" " * len(BODY) * 2)
        elif self.path.startswith("/slow-"):
            # /slow-NAME-WAIT-SPREAD: seconds before the answer and during it.
            name, wait, spread = self.path[6:].split("-")
            time.sleep(float(wait))
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Disposition", f'attachment; filename="{name}"')
            self.send_header("Content-Length", str(len(name) * 1000))
            http.server.BaseHTTPRequestHandler.end_headers(self)
            for _ in range(10):
                self.wfile.write(name.encode() * 100)
                self.wfile.flush()
                time.sleep(float(spread) / 10)
        elif self.path.startswith("/raw-"):
            self.raw(*self.path[1:].split("-")[1:])
        elif self.path.startswith("/start-"):
            self.reply(b"<title>Wait</title>" + STARTERS[self.path[7:]], "text/html")
        elif self.path.startswith("/blob.html"):
            self.reply(BLOB_PAGE, "text/html")
        elif self.path.startswith("/form.html"):
            self.reply(FORM_PAGE, "text/html")
        else:
            super().do_GET()

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if self.path == "/report" and "sid=ok" in (self.headers.get("Cookie") or ""):
            self.reply(PDF, "application/pdf")
        else:
            self.reply(b"<title>Forbidden</title><p>No</p>", "text/html", 403)

    def raw(self, version, framing, kind="bin"):
        """/raw-1.0-short: BODY over that HTTP version, its length told so."""
        pdf = kind == "pdf"
        body = PDF if pdf else BODY
        length = {
            "full": f"Content-Length: {len(body)}\r\n",
            "short": f"Content-Length: {len(body) + 1000}\r\n",
            "chunked": "Transfer-Encoding: chunked\r\n",
            "close": "",
        }[framing]
        if framing == "chunked":
            body = b"%x\r\n%s\r\n0\r\n\r\n" % (len(body), body)
        where = "inline" if pdf else f'attachment; filename="{version}-{framing}.bin"'
        self.wfile.write(
            f"HTTP/{version} 200 OK\r\n"
            f"Content-Type: application/{'pdf' if pdf else 'octet-stream'}\r\n"
            f"Content-Disposition: {where}\r\n{length}"
            "Connection: close\r\n\r\n".encode()
            + body
        )
        self.close_connection = True

    def reply(self, body, content_type, status=200):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        if self.path.startswith("/login"):
            self.send_header("Set-Cookie", "sid=ok; Path=/; HttpOnly")
        if content_type == "application/pdf":
            self.send_header("Content-Disposition", 'inline; filename="lecture 3.pdf"')
        http.server.BaseHTTPRequestHandler.end_headers(self)
        self.wfile.write(body)

    def end_headers(self):
        if self.path.startswith("/notes.bin"):
            self.send_header("Content-Disposition", 'attachment; filename="notes.bin"')
        super().end_headers()

    def log_message(self, *_):
        pass


@unittest.skipUnless(
    all(shutil.which(t) for t in ("labwc", "grim", "dbus-daemon", "firefox")),
    "desktop tools or Firefox unavailable",
)
class RealFirefoxDownloadTests(unittest.TestCase):
    def setUp(self):
        from test_runtime import keep_logs, wait_for

        self.keep_logs, self.wait_for = keep_logs, wait_for
        self.temporary = tempfile.TemporaryDirectory(prefix="desktop-download-")
        self.root = Path(self.temporary.name)
        served = self.root / "served"
        served.mkdir()
        (served / "notes.bin").write_bytes(BODY)
        (served / "page.html").write_text("<title>Just a page</title><p>Hello</p>")
        self.server = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0), functools.partial(Files, directory=served)
        )
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.previous = {
            k: os.environ.get(k) for k in ("AGENT_DESKTOP_STATE_DIR", "XDG_RUNTIME_DIR")
        }
        (self.root / "runtime").mkdir(mode=0o700)
        os.environ["AGENT_DESKTOP_STATE_DIR"] = str(self.root / "state")
        os.environ["XDG_RUNTIME_DIR"] = str(self.root / "runtime")
        self.session = core.create()["session"]
        self.token = core.manifest(self.session)["token"]

    def tearDown(self):
        self.keep_logs(self, self.root, self.session)
        core.destroy(self.session)
        self.wait_for(lambda: not owned_processes(self.token))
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

    def test_download_and_page(self):
        self.browser("start", url=f"{self.base}/page.html")
        self.assertTrue(self.browser("wait", text="Hello", timeout=30)["satisfied"])
        receipt = self.browser("download", url=f"{self.base}/notes.bin?sig=abc")
        self.assertTrue(receipt["downloaded"], receipt)
        self.assertEqual(receipt["bytes"], len(BODY))
        self.assertEqual(receipt["sha256"], hashlib.sha256(BODY).hexdigest())
        self.assertNotIn("completeness", receipt)
        # The tab stays on its page.
        self.assertEqual(self.browser("text", selector="p")["text"], "Hello")
        with self.assertRaisesRegex(core.DesktopError, "opened a page instead"):
            self.browser("download", url=f"{self.base}/page.html?x=1", timeout=20)

    def test_other_downloads_that_end_meanwhile_are_not_this_one(self):
        self.browser("start", url=f"{self.base}/page.html")
        self.assertTrue(self.browser("wait", text="Hello", timeout=30)["satisfied"])
        with self.assertRaisesRegex(core.DesktopError, "Still downloading"):
            self.browser("download", url=f"{self.base}/slow-first.bin-0-9", timeout=4)
        # Its answer comes after the first file is complete.
        receipt = self.browser(
            "download", url=f"{self.base}/slow-second.bin-9-0", to_file="wanted.bin"
        )
        self.assertEqual(receipt["name"], "second.bin", receipt)
        self.assertEqual(Path(receipt["file"]).read_bytes(), b"second.bin" * 1000)
        self.assertNotIn("completeness", receipt)

    def test_a_page_that_starts_the_download_itself(self):
        self.browser("start", url=f"{self.base}/page.html")
        self.assertTrue(self.browser("wait", text="Hello", timeout=30)["satisfied"])
        for way in STARTERS:
            with self.subTest(way):
                receipt = self.browser(
                    "download", url=f"{self.base}/start-{way}", to_file=f"{way}.bin"
                )
                body = b"notes" if way == "blob" else BODY
                self.assertEqual(Path(receipt["file"]).read_bytes(), body)
                self.assertEqual("completeness" in receipt, way == "blob", receipt)

    def test_a_cut_off_transfer_is_told_apart_where_it_can_be(self):
        self.browser("start", url=f"{self.base}/page.html")
        self.assertTrue(self.browser("wait", text="Hello", timeout=30)["satisfied"])
        with self.assertRaisesRegex(core.DesktopError, "cut off: "):
            self.browser("download", url=f"{self.base}/raw-1.0-short")
        for path, known in (
            ("1.0-close", False),
            ("1.1-close", False),
            ("1.0-full", True),
            ("1.1-full", True),
            ("1.1-chunked", True),
        ):
            with self.subTest(path):
                receipt = self.browser("download", url=f"{self.base}/raw-{path}")
                self.assertEqual(receipt["bytes"], len(BODY))
                self.assertEqual("completeness" not in receipt, known, receipt)
        # A redirect's own length says nothing about the file.
        for path, known in (("1.1-full", True), ("1.0-close", False)):
            with self.subTest(moved=path):
                receipt = self.browser("download", url=f"{self.base}/moved-{path}")
                self.assertEqual(receipt["bytes"], len(BODY))
                self.assertEqual("completeness" not in receipt, known, receipt)
        for path, known in (("1.0-close-pdf", False), ("1.0-full-pdf", True)):
            with self.subTest(path):
                receipt = self.browser("download", url=f"{self.base}/raw-{path}")
                self.assertTrue(receipt["from_viewer"])
                self.assertEqual("completeness" not in receipt, known, receipt)
        # The viewer waits for the missing bytes, so this ends by the timeout.
        with self.assertRaisesRegex(core.DesktopError, "nothing was saved"):
            self.browser("download", url=f"{self.base}/raw-1.0-short-pdf", timeout=5)

    def test_a_pdf_the_viewer_shows_is_saved_as_the_original_bytes(self):
        digest = hashlib.sha256(PDF).hexdigest()
        self.browser("start", url=f"{self.base}/doc.pdf")
        # Without the cookie the server refuses: a page, not a PDF.
        self.assertTrue(self.browser("wait", text="Sign in", timeout=30)["satisfied"])
        with self.assertRaisesRegex(core.DesktopError, "this tab shows no PDF"):
            self.browser("download")
        self.browser("open", url=f"{self.base}/login")
        receipt = self.browser("download", url=f"{self.base}/doc.pdf?sig=abc")
        self.assertTrue(receipt["downloaded"], receipt)
        self.assertTrue(receipt["from_viewer"])
        self.assertEqual(receipt["content_type"], "application/pdf")
        self.assertEqual(receipt["name"], "lecture 3.pdf")
        self.assertEqual(receipt["bytes"], len(PDF))
        self.assertEqual(receipt["sha256"], digest)
        path = Path(receipt["file"])
        self.assertEqual(path.parent.name, "Downloads")
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), digest)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertNotIn("sig=abc", json.dumps(receipt))
        # The tab shows the PDF now: without a url, that one is saved; a second
        # copy in Downloads gets a new name rather than replacing the first.
        again = self.browser("download")
        self.assertEqual(Path(again["file"]).name, "lecture 3(1).pdf")
        self.assertEqual(again["sha256"], digest)
        target = self.browser("download", to_file="course/lecture3.pdf")
        self.assertEqual(Path(target["file"]).read_bytes(), PDF)
        with self.assertRaisesRegex(core.DesktopError, "exists; pass overwrite"):
            self.browser("download", to_file="course/lecture3.pdf")
        self.assertEqual(
            self.browser("download", to_file="course/lecture3.pdf", overwrite=True)[
                "sha256"
            ],
            digest,
        )

    def test_a_large_pdf_crosses_in_chunks(self):
        self.browser("start", url=f"{self.base}/page.html")
        receipt = self.browser("download", url=f"{self.base}/big.pdf", timeout=120)
        self.assertTrue(receipt["from_viewer"], receipt)
        self.assertEqual(receipt["bytes"], len(BIG_PDF))
        self.assertEqual(receipt["sha256"], hashlib.sha256(BIG_PDF).hexdigest())
        self.assertEqual(Path(receipt["file"]).read_bytes(), BIG_PDF)

    def test_a_posted_or_blob_pdf_is_saved_from_the_tab(self):
        digest = hashlib.sha256(PDF).hexdigest()
        self.browser("start", url=f"{self.base}/login")
        self.assertTrue(self.browser("wait", text="Signed in", timeout=30)["satisfied"])
        self.browser("open", url=f"{self.base}/form.html")
        self.browser("click", text="Make report")
        self.wait_for(
            lambda: self.browser("tabs")["tabs"][-1]["url"].endswith("/report"), 30
        )
        receipt = self.wait_for(lambda: self.saved_from_tab(), 30)
        self.assertEqual(receipt["sha256"], digest)
        self.assertEqual(receipt["name"], "lecture 3.pdf")
        self.browser("open", url=f"{self.base}/blob.html")
        self.assertTrue(self.browser("wait", text="ready", timeout=30)["satisfied"])
        self.browser("click", text="Open blob")
        self.wait_for(
            lambda: self.browser("tabs")["tabs"][-1]["url"].startswith("blob:"), 30
        )
        receipt = self.wait_for(lambda: self.saved_from_tab(), 30)
        self.assertEqual(receipt["sha256"], digest)
        self.assertTrue(receipt["name"].endswith(".pdf"), receipt)

    def saved_from_tab(self):
        try:
            return self.browser("download")
        except core.DesktopError as error:
            if "this tab shows no PDF" in str(error):
                return None  # the viewer is still loading
            raise


class PdfNameTests(unittest.TestCase):
    def test_names(self):
        self.assertEqual(pdf_name("lecture 3.pdf", None), "lecture 3.pdf")
        self.assertEqual(pdf_name("../../x", None), "_.._x.pdf")
        self.assertEqual(pdf_name(None, "https://s.test/a/b%20c.PDF?sig=1"), "b c.PDF")
        self.assertEqual(pdf_name(None, "https://s.test/"), "document.pdf")
        self.assertEqual(pdf_name("", "blob:https://s.test/1234"), "document.pdf")

    def test_a_long_name_fits_with_its_part_file(self):
        # 120 characters but 360 bytes: over the 255-byte name limit as it was.
        long = pdf_name("講義資料" * 30 + ".pdf", None)
        self.assertTrue(long.endswith(".pdf"), long)
        self.assertLessEqual(len(long.encode()), 200)
        self.assertTrue(long.startswith("講義資料"))
        self.assertEqual(len(pdf_name("a" * 300, None).encode()), 200)
        with tempfile.TemporaryDirectory() as folder:
            part = Path(folder) / f".{long[:-4]}(12).pdf.0123abcd.part"
            os.close(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))


if __name__ == "__main__":
    unittest.main()
