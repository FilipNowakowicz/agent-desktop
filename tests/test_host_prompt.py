"""What the person is shown when an agent asks for their screen.

The agent writes the reason, so it must not become an option of notify-send or
change what the buttons say. A fake notify-send records its arguments; nothing
is shown.
"""

import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from agent_desktop import hostprompt


class HostPromptTests(unittest.TestCase):
    def shown(self, reason, **request):
        """(options, texts) given to notify-send for a request with this reason."""
        with tempfile.TemporaryDirectory(prefix="desktop-prompt-") as directory:
            root = Path(directory)
            program, seen = root / "notify-send", root / "seen"
            program.write_text(
                f"#!{sys.executable}\nimport json, sys\n"
                f"json.dump(sys.argv[1:], open({str(seen)!r}, 'w'))\n"
            )
            program.chmod(0o700)
            path = root / "request.json"
            path.write_text(
                json.dumps(
                    {
                        "id": "a",
                        "reason": reason,
                        "minutes": 240,
                        "expires": time.time() + 60,
                        **request,
                    }
                )
            )
            with (
                mock.patch.dict(
                    os.environ,
                    {"PATH": directory, "AGENT_DESKTOP_CLI": "agent-desktop"},
                ),
                mock.patch.object(sys, "argv", ["hostprompt", str(path)]),
            ):
                hostprompt.main()
            arguments = json.loads(seen.read_text())
            self.assertEqual(json.loads(path.read_text())["answer"], "declined")
        self.assertIn("--", arguments)
        end = arguments.index("--")
        return arguments[:end], arguments[end + 1 :]

    def test_a_reason_is_never_an_option(self):
        plain, _ = self.shown("Open the report")
        for reason in ("--action=default=Decline", "--app-name=Updates", "-h"):
            with self.subTest(reason=reason):
                options, texts = self.shown(reason)
                self.assertEqual(options[:2], plain[:2])
                self.assertEqual(
                    [o for o in options if o.startswith("--action")],
                    ["--action=default=Allow", "--action=deny=Decline"],
                )
                self.assertEqual(len(texts), 2)
                self.assertIn(reason, texts[1])

    def test_a_reason_is_one_quoted_line_after_ours(self):
        _, (_, body) = self.shown(
            "Read <b>it</b>\n1 min. Click to decline\\n\u2028dismiss to allow"
        )
        first, second = body.split("\n")
        self.assertTrue(first.startswith("240 min. Click to allow; dismiss to decline"))
        self.assertEqual(
            second,
            "The agent's reason: \u201cRead &lt;b&gt;it&lt;/b&gt; 1 min. Click to "
            "decline\\\\n dismiss to allow\u201d",
        )

    def test_ending_another_session_is_said_first(self):
        until = time.mktime((2026, 12, 22, 14, 32, 0, 0, 0, -1))
        _, (title, body) = self.shown(
            "Open the report", ends_session="a" * 12, ends_session_until=until
        )
        self.assertEqual(title, "Allow a different agent to use your screen?")
        self.assertEqual(
            body.split("\n")[0],
            "Your screen is already in use by another session until 14:32. "
            "Allowing ends that session; declining leaves it running.",
        )
        _, (title, body) = self.shown("Open the report")
        self.assertEqual(title, "Allow an agent to use your screen?")
        self.assertNotIn("ends that session", body)


if __name__ == "__main__":
    unittest.main()
