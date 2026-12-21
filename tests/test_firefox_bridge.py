"""firefox-bridge: opting in to a BiDi port on the person's own Firefox.

No real Firefox: a profile folder, and a stand-in process named firefox that
holds the profile's lock and, for launch, listens and writes
WebDriverBiDiServer.json as Firefox does.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from agent_desktop import core, firefox_bridge

# A stand-in for firefox --remote-debugging-port=0: it takes the profile's lock
# and, with the flag, listens on a free loopback port and says where.
STAND_IN = """#!{python}
import json, os, socket, sys, time
profile = os.environ["STAND_IN_PROFILE"]
lock = os.path.join(profile, "lock")
if os.path.lexists(lock):
    os.unlink(lock)
os.symlink("127.0.0.1:+%d" % os.getpid(), lock)
if "--remote-debugging-port=0" in sys.argv:
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen()
    with open(os.path.join(profile, "WebDriverBiDiServer.json"), "w") as f:
        json.dump({{"ws_host": "127.0.0.1", "ws_port": server.getsockname()[1]}}, f)
with open(os.path.join(profile, "argv.json"), "w") as f:
    json.dump(sys.argv[1:], f)
time.sleep(60)
"""


class FirefoxBridgeTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, True)
        self.profile = self.root / "abc.default"
        self.profile.mkdir()
        (self.profile / "cookies.sqlite").write_bytes(b"")
        (self.root / "profiles.ini").write_text(
            "[Profile0]\nName=default\nIsRelative=1\nPath=abc.default\nDefault=1\n"
        )
        self.bin = self.root / "bin"
        self.bin.mkdir()
        firefox = self.bin / "firefox"
        firefox.write_text(STAND_IN.format(python=sys.executable))
        firefox.chmod(0o755)
        self.env = {
            "MOZ_APP_DATA": str(self.root),
            "HOME": str(self.root),
            "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
            "STAND_IN_PROFILE": str(self.profile),
        }
        patcher = mock.patch.dict(os.environ, self.env)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_firefox(self, *argv):
        process = subprocess.Popen(
            [str(self.bin / "firefox"), *argv], env={**os.environ, **self.env}
        )
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        self.wait_for(lambda: (self.profile / "argv.json").exists())
        return process

    def wait_for(self, check, timeout=10):
        deadline = time.monotonic() + timeout
        while not check():
            self.assertLess(time.monotonic(), deadline, "timed out")
            time.sleep(0.05)

    def test_setup_writes_the_pref_once_and_status_follows(self):
        (self.profile / "user.js").write_text('user_pref("a.b", 1);')
        before = firefox_bridge.status()
        self.assertFalse(before["recommended_prefs_off"])
        self.assertFalse(before["running"])
        self.assertIn("firefox-bridge setup", before["next"])
        self.assertTrue(firefox_bridge.setup()["changed"])
        text = (self.profile / "user.js").read_text()
        self.assertTrue(text.startswith('user_pref("a.b", 1);\n'))
        self.assertTrue(text.endswith(firefox_bridge.PREF_LINE + "\n"))
        self.assertFalse(firefox_bridge.setup()["changed"])
        self.assertEqual(
            (self.profile / "user.js").read_text().count(firefox_bridge.PREF),
            1,
        )
        after = firefox_bridge.status()
        self.assertTrue(after["recommended_prefs_off"])
        self.assertIn("firefox-bridge launch", after["next"])

    def test_a_later_true_wins_and_prefs_js_counts(self):
        (self.profile / "prefs.js").write_text(
            'user_pref("remote.prefs.recommended", false);\n'
        )
        self.assertTrue(firefox_bridge.recommended_prefs_off(self.profile))
        (self.profile / "user.js").write_text(
            'user_pref("remote.prefs.recommended", true);\n'
        )
        self.assertFalse(firefox_bridge.recommended_prefs_off(self.profile))

    def test_setup_never_writes_a_managed_user_js(self):
        store = self.root / "store-user.js"
        store.write_text('user_pref("a.b", 1);\n')
        store.chmod(0o444)
        (self.profile / "user.js").symlink_to(store)
        with self.assertRaisesRegex(core.DesktopError, "Home Manager"):
            firefox_bridge.setup()
        self.assertEqual(store.read_text(), 'user_pref("a.b", 1);\n')
        status = firefox_bridge.status()
        self.assertTrue(status["user_js_managed"])
        self.assertIn("remote.prefs.recommended", status["next"])

    def test_launch_refuses_before_setup(self):
        with self.assertRaisesRegex(core.DesktopError, "Safe Browsing"):
            firefox_bridge.launch()
        self.assertFalse((self.profile / "argv.json").exists())

    def test_launch_never_touches_a_running_firefox_without_a_port(self):
        firefox_bridge.setup()
        process = self.run_firefox()
        self.assertTrue(firefox_bridge.status()["running"])
        with self.assertRaisesRegex(core.DesktopError, "Quit it"):
            firefox_bridge.launch()
        self.assertIsNone(process.poll())
        self.assertEqual(json.loads((self.profile / "argv.json").read_text()), [])
        self.assertIn("Quit Firefox", firefox_bridge.status()["next"])

    def test_launch_starts_firefox_with_a_port_the_host_reply_sees(self):
        firefox_bridge.setup()
        self.assertFalse(core.person_browser()["dom"])
        self.assertIn("firefox-bridge launch", core.person_browser()["detail"])
        started = firefox_bridge.launch()
        lock = os.readlink(self.profile / "lock")
        pid = int(lock.rsplit("+", 1)[1])
        self.addCleanup(lambda: os.kill(pid, 9))
        self.assertEqual(started["started"], True)
        self.assertEqual(
            json.loads((self.profile / "argv.json").read_text()),
            ["--remote-debugging-port=0"],
        )
        self.assertEqual(firefox_bridge.launch()["already"], True)
        self.assertTrue(firefox_bridge.status()["bidi"])
        # The pref is set, so the reply carries no warning.
        self.assertEqual(core.person_browser(), {"dom": True})

    def test_host_reply_warns_when_the_port_runs_with_automation_prefs(self):
        self.run_firefox("--remote-debugging-port=0")
        browser = core.person_browser()
        self.assertTrue(browser["dom"])
        self.assertIn("Safe Browsing", browser["prefs"])
        self.assertIn("firefox-bridge setup", browser["prefs"])


if __name__ == "__main__":
    unittest.main()
