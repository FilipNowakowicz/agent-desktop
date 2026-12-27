"""Host sessions act on a person's own desktop only after approval.

A private headless session stands in for the person's desktop, so these tests
never touch the real screen; notifications are disabled.
"""

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from test_runtime import wait_for

from agent_desktop import core
from agent_desktop.wayland import InputActivity
from agent_desktop.worker import Worker, owned_processes

# The command line in a process of its own, as another client would run it.
CLI = "from agent_desktop.cli import main; raise SystemExit(main())"


@unittest.skipUnless(
    all(shutil.which(t) for t in ("labwc", "grim", "foot", "dbus-daemon")),
    "desktop tools unavailable",
)
class HostTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="desktop-host-")
        self.root = Path(self.temporary.name)
        keys = (
            "AGENT_DESKTOP_STATE_DIR",
            "XDG_RUNTIME_DIR",
            "WAYLAND_DISPLAY",
            "HYPRLAND_INSTANCE_SIGNATURE",
            "AGENT_DESKTOP_HOST_NOTIFY",
        )
        self.previous = {k: os.environ.get(k) for k in keys}
        (self.root / "runtime").mkdir(mode=0o700)
        os.environ["AGENT_DESKTOP_STATE_DIR"] = str(self.root / "state")
        os.environ["XDG_RUNTIME_DIR"] = str(self.root / "runtime")
        os.environ["AGENT_DESKTOP_HOST_NOTIFY"] = "0"
        os.environ.pop("HYPRLAND_INSTANCE_SIGNATURE", None)
        # The stand-in for the person's desktop.
        self.person = core.create()["session"]
        self.sessions = [self.person]
        os.environ["WAYLAND_DISPLAY"] = core.manifest(self.person)["wayland_display"]

    def tearDown(self):
        for session in reversed(self.sessions):
            token = core.manifest(session)["token"]
            core.destroy(session)
            wait_for(lambda token=token: not owned_processes(token))
        for key, value in self.previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.temporary.cleanup()

    def person_terminal(self):
        directory = self.root / "fixture"
        directory.mkdir()
        script = Path(__file__).resolve().parents[1] / "scripts/m0_terminal.py"
        core.request(
            self.person,
            "launch",
            argv=[
                "foot",
                "--config=/dev/null",
                sys.executable,
                str(script),
                str(directory),
            ],
        )
        wait_for((directory / "ready").exists)
        time.sleep(0.4)
        return directory

    def approved(self, minutes=1):
        result = {}

        def ask():
            result.update(core.request_host("Open the report", minutes, wait=20))

        asking = threading.Thread(target=ask)
        asking.start()
        wait_for((core.state_root() / core.HOST_REQUEST).exists)
        self.assertEqual(core.answer_host(True)["answer"], "approved")
        asking.join(20)
        self.sessions.append(result["session"])
        return result["session"]

    def test_only_with_approval(self):
        # No Firefox with a BiDi port: the replies say so before approval.
        os.environ["MOZ_APP_DATA"] = str(self.root / "no-firefox")
        self.addCleanup(os.environ.pop, "MOZ_APP_DATA", None)
        with self.assertRaisesRegex(core.DesktopError, "approval"):
            core.create("host")
        threading.Timer(0.5, core.answer_host, (False,)).start()
        with self.assertRaisesRegex(core.DesktopError, "declined"):
            core.request_host("Open the report", 1, wait=20)
        # Without an answer the call returns, and the request stays open.
        pending = core.request_host("Open the report", 1, wait=0.2)
        self.assertEqual(pending["status"], "pending")
        self.assertFalse(pending["browser"]["dom"])
        threading.Timer(0.3, core.answer_host, (True,)).start()
        approved = core.request_host("Open the report", 1, wait=20)
        self.sessions.append(approved["session"])
        self.assertIn("BiDi", approved["browser"]["detail"])
        core.stop_host()
        with mock.patch.object(core, "HOST_REQUEST_SECONDS", 0.3):
            core.request_host("Expire", 1, wait=0)
            time.sleep(0.5)
            with self.assertRaisesRegex(core.DesktopError, "No answer"):
                core.request_host("Expire", 1, wait=1)

    def test_client_approval_starts_without_a_request(self):
        # The client asked the person before the call: no request file, no wait.
        self.assertFalse(core.client_approves_host({}))
        self.assertFalse(
            core.client_approves_host({"AGENT_DESKTOP_HOST_APPROVAL": "1"})
        )
        self.assertTrue(
            core.client_approves_host({"AGENT_DESKTOP_HOST_APPROVAL": "client"})
        )
        started = time.monotonic()
        result = core.request_host("Open the report", 1, client_approved=True)
        self.sessions.append(result["session"])
        self.assertLess(time.monotonic() - started, 20)
        self.assertEqual(result["approved"], "by the client")
        self.assertEqual(core.active_host_session(), result["session"])
        info = core.manifest(result["session"])  # what a shell shows of it
        self.assertEqual(info["reason"], "Open the report")
        self.assertEqual(info["client_pids"][:2], [os.getpid(), os.getppid()])
        self.assertFalse((core.state_root() / core.HOST_REQUEST).exists())
        with self.assertRaisesRegex(core.DesktopError, "Minutes"):
            core.request_host("Too long", 999, client_approved=True)

    def test_acts_on_the_desktop_and_leaves_it_open(self):
        fixture = self.person_terminal()
        host = self.approved()
        self.assertEqual(core.active_host_session(), host)
        self.assertEqual(core.request_host("again", 1)["session"], host)
        window = core.request(host, "windows")["windows"][0]
        core.request(host, "focus", window=window["id"])
        observation = core.request(host, "screenshot")["observation"]
        core.request(host, "type", text="from the agent\n", observation=observation)
        wait_for((fixture / "typed.txt").exists)
        self.assertEqual((fixture / "typed.txt").read_text(), "from the agent")
        for operation in ("take", "ui", "request_human"):
            with self.assertRaisesRegex(core.DesktopError, "not available on the host"):
                core.request(host, operation, reason="x")
        core.stop_host()
        self.assertIsNone(core.active_host_session())
        # The person's window and desktop are untouched.
        self.assertEqual(len(core.request(self.person, "windows")["windows"]), 1)
        self.assertEqual(core.request(self.person, "status")["status"], "ready")

    def test_only_the_approved_client_can_use_the_session(self):
        host = self.approved()
        key = core.HOST_KEYS[host]
        self.assertNotIn(key, (core.session_path(host) / "session.json").read_text())
        holder = core.request(host, "lease", "agent-1")["lease"]["holder"]
        command = [sys.executable, "-c", CLI]

        def other(*arguments, **environment):
            return subprocess.run(
                [*command, *arguments],
                env={**os.environ, **environment},
                capture_output=True,
                text=True,
                timeout=60,
            )

        # Another process finds the session, and claims the first one's name.
        self.assertIn(host, other("list").stdout)
        for arguments in (
            ("screenshot", host),
            ("windows", host),
            ("move", host, "1", "1"),
        ):
            with self.subTest(arguments=arguments):
                refused = other("--controller", holder, *arguments)
                self.assertNotEqual(refused.returncode, 0)
                self.assertIn("HostNotApproved", refused.stdout + refused.stderr)
        self.assertFalse(list(core.session_path(host).glob("screenshots/*")))
        wrong = other("windows", host, AGENT_DESKTOP_HOST_KEY="guess")
        self.assertIn("HostNotApproved", wrong.stdout + wrong.stderr)
        # The key given at approval is what counts.
        allowed = other("windows", host, AGENT_DESKTOP_HOST_KEY=key)
        self.assertEqual(allowed.returncode, 0, allowed.stderr)
        # The person needs no key to end it.
        self.assertEqual(other("host", "stop").returncode, 0)
        with self.assertRaisesRegex(core.DesktopError, "has ended"):
            core.request(host, "windows")

    def test_a_refused_client_does_not_prolong_the_lease(self):
        host = self.approved()
        core.request(host, "lease", "agent-1", seconds=1)
        # Another client names the holder: neither a refusal nor a status counts.
        with mock.patch.dict(core.HOST_KEYS, clear=True):
            until = time.monotonic() + 1.5
            while time.monotonic() < until:
                with self.assertRaisesRegex(core.DesktopError, "HostNotApproved"):
                    core.request(host, "windows", "agent-1")
                core.request(host, "status", "agent-1")
                time.sleep(0.1)
        core.request(host, "lease", "agent-2")

    def test_a_busy_session_still_counts_as_running(self):
        host = self.approved()
        worker = core.manifest(host)["worker_pid"]
        os.kill(worker, signal.SIGSTOP)  # as if in the middle of a long request
        try:
            started = time.monotonic()
            self.assertEqual(core.active_host_session(), host)
            self.assertLess(time.monotonic() - started, 2)
        finally:
            os.kill(worker, signal.SIGCONT)

    def test_host_start_prints_the_key_for_later_commands(self):
        started = subprocess.run(
            [sys.executable, "-c", CLI, "host", "start", "--minutes=1"],
            env=os.environ,
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(started.returncode, 0, started.stderr)
        result = json.loads(started.stdout)
        self.sessions.append(result["session"])
        with self.assertRaisesRegex(core.DesktopError, "HostNotApproved"):
            core.request(result["session"], "windows")
        with mock.patch.dict(os.environ, {core.HOST_KEY: result["host_key"]}):
            core.request(result["session"], "windows")

    def test_pauses_while_the_person_uses_the_computer(self):
        self.person_terminal()
        host = self.approved()
        time.sleep(1)  # the person has been idle
        core.request(host, "move", x=20, y=20)
        time.sleep(0.6)  # the agent looks and thinks between steps
        # The person moves their own mouse (another device on the same seat).
        core.request(self.person, "move", x=200, y=200)
        with self.assertRaisesRegex(core.DesktopError, "UserActive"):
            core.request(host, "move", x=30, y=30)
        time.sleep(4.5)
        core.request(host, "move", x=40, y=40)

    def test_a_click_on_the_sessions_own_controls_does_not_pause(self):
        self.person_terminal()
        self.assertIsNone(core.continue_host()["session"])
        host = self.approved()
        time.sleep(1)
        observation = core.request(host, "screenshot")["observation"]
        core.request(self.person, "move", x=200, y=200)
        self.assertEqual(core.continue_host()["session"], host)
        time.sleep(0.6)  # well within the usual pause
        core.request(host, "move", x=30, y=30, observation=observation)
        # Someone who goes on using the computer still comes first.
        time.sleep(1)
        core.request(self.person, "move", x=200, y=200)
        core.continue_host()
        self.person_moves_mouse(1.5)
        with self.assertRaisesRegex(core.DesktopError, "UserActive"):
            core.request(host, "move", x=40, y=40)
        # And saying so once does not cover what they do later.
        time.sleep(4.5)
        core.request(host, "move", x=40, y=40)
        time.sleep(1)
        core.request(self.person, "move", x=210, y=210)
        with self.assertRaisesRegex(core.DesktopError, "UserActive"):
            core.request(host, "move", x=50, y=50)

    def test_old_screenshots_and_locked_screens_are_refused(self):
        self.person_terminal()
        host = self.approved()
        time.sleep(1)
        observation = core.request(host, "screenshot")["observation"]
        core.request(self.person, "move", x=200, y=200)
        time.sleep(3.5)  # the pause is over, but the screenshot predates it
        with self.assertRaisesRegex(core.DesktopError, "after your last screenshot"):
            core.request(host, "move", x=30, y=30, observation=observation)
        # A picture the agent has not seen yet does not make it current.
        batch = core.run_actions(
            host,
            [{"action": "screenshot"}, {"action": "move", "x": 30, "y": 30}],
            observation,
        )
        self.assertEqual(batch["completed"], 1)
        self.assertIn("after your last screenshot", batch["stopped"]["reason"])
        fresh = core.request(host, "screenshot")["observation"]
        core.request(host, "move", x=30, y=30, observation=fresh)
        # A screen locker is running: nothing is sent until it is gone.
        locker = subprocess.Popen(
            [
                sys.executable,
                "-c",
                "open('/proc/self/comm', 'w').write('swaylock'); "
                "import time; time.sleep(30)",
            ]
        )
        try:
            wait_for(
                lambda: (
                    Path(f"/proc/{locker.pid}/comm").read_text().strip() == "swaylock"
                )
            )
            with self.assertRaisesRegex(core.DesktopError, "screen is locked"):
                core.request(host, "move", x=40, y=40)
        finally:
            locker.kill()
            locker.wait()
        core.request(host, "move", x=40, y=40)

    @unittest.skipUnless(shutil.which("firefox"), "Firefox unavailable")
    def test_works_in_the_person_firefox_in_background_tabs(self):
        # The person's Firefox, started with a BiDi port and its own profile.
        profiles = self.root / "mozilla"
        (profiles / "person").mkdir(parents=True)
        # As firefox-bridge setup leaves it: Firefox keeps its own settings.
        (profiles / "person/user.js").write_text(
            'user_pref("remote.prefs.recommended", false);\n'
        )
        page = self.root / "mine.html"
        page.write_text("<title>Their tab</title><button>Danger</button>")
        os.environ["MOZ_APP_DATA"] = str(profiles)
        self.addCleanup(os.environ.pop, "MOZ_APP_DATA", None)
        core.request(
            self.person,
            "launch",
            argv=[
                "firefox",
                "--profile",
                str(profiles / "person"),
                "--remote-debugging-port=0",
                page.as_uri(),
                # A privileged page: listing tabs must not fail on it.
                "about:preferences",
            ],
        )
        wait_for((profiles / "person/WebDriverBiDiServer.json").exists, timeout=30)
        self.assertEqual(core.person_browser(), {"dom": True})
        host = self.approved()

        def browser(action, **arguments):
            return core.request(host, "browser", action=action, **arguments)

        tabs = browser("start")["tabs"]
        self.assertEqual(tabs[0]["title"], "Their tab")
        browser("tabs", tab=0)
        self.assertIn("Danger", browser("text")["text"])
        # Their current tab is not acted on unless named explicitly.
        with self.assertRaisesRegex(core.DesktopError, "tabs you opened"):
            browser("click", text="Danger")
        work = self.root / "work.html"
        work.write_text(
            "<title>Agent tab</title><input id=q>"
            "<button onclick=\"document.title='done '+q.value\">Go</button>"
        )
        browser("open", url=work.as_uri(), new_tab=True)
        done = browser(
            "steps",
            steps=[
                {"action": "fill", "selector": "#q", "value": "ok"},
                {"action": "click", "text": "Go"},
            ],
        )
        self.assertIsNone(done["stopped"], done)
        titles = [t["title"] for t in browser("tabs")["tabs"]]
        self.assertEqual(titles[0], "Their tab")
        self.assertEqual(titles[-1], "done ok")
        closed = browser("close")
        self.assertEqual(len(closed["tabs"]), len(titles) - 1)
        with self.assertRaisesRegex(core.DesktopError, "target_lost"):
            browser("close")
        # Discovery must still work, and stable IDs can explicitly select a tab
        # on the private desktop standing in for the person's Firefox.
        remaining = browser("tabs")["tabs"]
        self.assertEqual(len(remaining), len(titles) - 1)
        self.assertIn("Danger", browser("text", context=tabs[0]["context"])["text"])
        with self.assertRaisesRegex(core.DesktopError, "tabs you opened"):
            browser("click", text="Danger")

    def test_stop_ends_a_long_browser_batch(self):
        """Without a Firefox: the worker's own wait and batch loop."""
        worker = Worker.__new__(Worker)
        worker.stop = False
        worker.info = {
            "mode": "host",
            "runtime": str(self.root),
            "expires_at": time.time() + 60,
        }
        worker.browser_request = lambda step: worker.pause(20) or {"satisfied": True}
        stopping = threading.Timer(0.5, (self.root / "stop-requested").touch)
        stopping.start()
        started = time.monotonic()
        result = worker.browser_steps([{"action": "wait", "seconds": 20}] * 3)
        self.assertLess(time.monotonic() - started, 5)
        self.assertEqual(result["completed"], 0)
        self.assertIn("was stopped", result["stopped"]["reason"])

    @unittest.skipUnless(shutil.which("systemd-inhibit"), "no systemd-inhibit")
    def test_keeps_the_computer_awake_until_it_ends(self):
        def inhibitors():
            listing = subprocess.run(
                ["systemd-inhibit", "--list", "--no-pager"],
                capture_output=True,
                text=True,
            ).stdout
            return f"Host session {host}" in listing

        host = self.approved()
        if not inhibitors():
            self.skipTest("no logind inhibitors here")
        core.stop_host()
        wait_for(lambda: not inhibitors())

    def typing(self, host, text):
        """Type in the background; returns a function that waits for the outcome."""
        outcome = {}

        def send():
            try:
                outcome["reply"] = core.request(host, "type", text=text)
            except core.DesktopError as error:
                outcome["error"] = str(error)

        thread = threading.Thread(target=send)
        thread.start()

        def finished():
            thread.join(60)
            self.assertFalse(thread.is_alive())
            return outcome

        return finished

    def person_moves_mouse(self, seconds):
        time.sleep(0.5)  # the typing has begun
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            core.request(self.person, "move", x=200, y=200)
            core.request(self.person, "move", x=230, y=230)
            time.sleep(0.05)

    def needs_idle_notify_2(self):
        """Older compositors (labwc 0.7 on Ubuntu 24.04) cannot tell a person's
        input from an idle inhibitor, so typing does not look for the person."""
        info = core.manifest(self.person)
        activity = InputActivity(Path(info["runtime"]) / info["wayland_display"])
        self.addCleanup(activity.close)
        if not activity.ignores_inhibitors:
            self.skipTest("the compositor has only ext-idle-notify version 1")

    def test_stop_and_expiry_end_long_typing(self):
        self.person_terminal()
        host = self.approved()
        finished = self.typing(host, "a" * 3000)
        time.sleep(1)
        started = time.monotonic()
        core.stop_host()
        self.assertLess(time.monotonic() - started, 5)
        self.assertIn("was stopped", finished().get("error", ""))
        time.sleep(0.5)
        host = self.approved(minutes=0.05)
        finished = self.typing(host, "a" * 3000)
        self.assertIn("expired", finished().get("error", ""))
        self.assertLess(time.time() - core.manifest(host)["expires_at"], 5)
        wait_for(lambda: core.manifest(host)["status"] == "stopped")

    def test_long_typing_stops_for_the_person(self):
        self.needs_idle_notify_2()
        self.person_terminal()
        host = self.approved()
        time.sleep(1)
        finished = self.typing(host, "a" * 3000)
        self.person_moves_mouse(8)
        # Not the refusal of a request that starts while the person is active.
        self.assertRegex(
            finished().get("error", ""), "Typing stopped after .*person is using"
        )

    def test_long_typing_stops_for_a_new_window(self):
        self.person_terminal()
        host = self.approved()
        time.sleep(1)
        finished = self.typing(host, "a" * 3000)
        time.sleep(0.5)
        core.request(self.person, "launch", argv=["foot", "--config=/dev/null", "cat"])
        self.assertIn("took the focus", finished().get("error", ""))

    def test_typing_many_lines_stops_for_the_person(self):
        """Lines are sent separately, so the count of sent characters can step
        over every multiple of 200."""
        self.needs_idle_notify_2()
        core.request(self.person, "launch", argv=["foot", "--config=/dev/null", "cat"])
        wait_for(lambda: core.request(self.person, "windows")["windows"])
        host = self.approved()
        time.sleep(1)
        finished = self.typing(host, "aa\n" + ("a" * 19 + "\n") * 150)
        self.person_moves_mouse(8)
        # Not the refusal of a request that starts while the person is active.
        self.assertRegex(
            finished().get("error", ""), "Typing stopped after .*person is using"
        )

    def test_long_typing_without_interruption_is_complete(self):
        fixture = self.person_terminal()
        host = self.approved()
        time.sleep(1)
        text = "abcdefghi " * 65 + "end"
        core.request(host, "type", text=text + "\n")
        wait_for((fixture / "typed.txt").exists)
        self.assertEqual((fixture / "typed.txt").read_text(), text)

    def test_expires(self):
        host = self.approved(minutes=0.02)
        status = core.host_status()
        self.assertEqual(status["session"], host)
        self.assertLessEqual(status["seconds_left"], 2)
        wait_for(lambda: core.manifest(host)["status"] == "stopped", timeout=10)
        self.assertIsNone(core.active_host_session())

    def test_expires_when_the_clock_is_set_back(self):
        # Approved while this process's clock is an hour ahead of the worker's:
        # to the worker, a clock set back an hour after the approval.
        real = time.time
        with mock.patch("time.time", lambda: real() + 3600):
            host = self.approved(minutes=0.05)
        self.assertGreater(core.manifest(host)["expires_at"], real() + 3000)
        self.assertLessEqual(core.host_status()["seconds_left"], 3)
        wait_for(lambda: core.manifest(host)["status"] == "stopped", timeout=10)


class HostLaunchTests(unittest.TestCase):
    def test_launches_outside_the_session(self):
        worker = Worker.__new__(Worker)
        worker.env = {"PATH": os.environ["PATH"], "HYPRLAND_INSTANCE_SIGNATURE": "x"}
        calls = []

        def run(argv, **_):
            calls.append(argv)
            return mock.Mock(returncode=0, stdout="ok", stderr="")

        with (
            mock.patch("shutil.which", lambda name, path=None: f"/bin/{name}"),
            mock.patch("subprocess.run", run),
        ):
            result = worker.launch_on_host(["/bin/firefox", "a b"], "/home/u")
        self.assertEqual(result["launched_via"], "hyprctl")
        self.assertEqual(
            calls[0],
            ["hyprctl", "dispatch", "exec", "cd /home/u && exec /bin/firefox 'a b'"],
        )
        worker.env = {"PATH": "/nonexistent"}
        with mock.patch("shutil.which", lambda name, path=None: None):
            with self.assertRaisesRegex(ValueError, "outside the session"):
                worker.launch_on_host(["/bin/firefox"], "/home/u")


class KeysymFallbackTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("labwc"), "labwc unavailable")
    def test_undumpable_compositor(self):
        # Like Hyprland with CAP_SYS_NICE, init's memory map is unreadable.
        from agent_desktop.wayland import Keysyms

        self.assertEqual(Keysyms(1).resolve("Return"), 0xFF0D)


class HostPromptTests(unittest.TestCase):
    def test_click_and_dismiss_are_recorded(self):
        import json
        import subprocess

        for printed, expected in (("default", "approved"), ("", "declined")):
            with (
                tempfile.TemporaryDirectory() as directory,
                self.subTest(printed=printed),
            ):
                fake = Path(directory) / "notify-send"
                fake.write_text(f"#!/bin/sh\nprintf '{printed}'\n")
                fake.chmod(0o755)
                path = Path(directory) / "request.json"
                request = {
                    "id": "r1",
                    "reason": "x",
                    "minutes": 1,
                    "expires": time.time() + 30,
                }
                path.write_text(json.dumps(request))
                env = {**os.environ, "PATH": f"{directory}:{os.environ['PATH']}"}
                subprocess.run(
                    [sys.executable, "-m", "agent_desktop.hostprompt", str(path)],
                    env=env,
                    check=True,
                    timeout=30,
                )
                self.assertEqual(json.loads(path.read_text())["answer"], expected)
