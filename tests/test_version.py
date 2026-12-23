"""--version and doctor report the installed package's own metadata."""

import contextlib
import io
import os
import sys
import unittest
from importlib import metadata
from unittest import mock

from agent_desktop import cli, doctor, mcp_server, printed


class VersionTests(unittest.TestCase):
    def printed_version(self):
        output = io.StringIO()
        with (
            mock.patch.dict(os.environ),
            mock.patch.object(sys, "argv", ["agent-desktop", "--version"]),
            contextlib.redirect_stdout(output),
            self.assertRaises(SystemExit) as raised,
        ):
            cli.main()
        self.assertFalse(raised.exception.code)
        return output.getvalue().strip()

    def test_reads_the_installed_metadata(self):
        installed = metadata.version("agent-desktop")
        self.assertEqual(self.printed_version(), f"agent-desktop {installed}")
        with mock.patch.object(metadata, "version", return_value="9.8.7") as version:
            self.assertEqual(self.printed_version(), "agent-desktop 9.8.7")
            with mock.patch.dict(os.environ):
                self.assertEqual(doctor.doctor()["version"], "9.8.7")
        version.assert_called_with("agent-desktop")

    def test_the_mcp_server_tells_clients_the_same_version(self):
        # Not the MCP SDK's version, which is the default.
        options = mcp_server.mcp._mcp_server.create_initialization_options()
        self.assertEqual(options.server_version, metadata.version("agent-desktop"))

    def test_commands_do_not_receive_the_option(self):
        for command in ("view", "take"):
            with (
                mock.patch.dict(os.environ),
                mock.patch.object(sys, "argv", ["agent-desktop", command, "abc"]),
                mock.patch.object(cli, command, return_value={}) as called,
                contextlib.redirect_stdout(io.StringIO()),
            ):
                self.assertEqual(cli.main(), 0)
            self.assertEqual(called.call_args.kwargs["session"], "abc")
            self.assertNotIn("version", called.call_args.kwargs)

    def test_a_copy_that_is_not_installed_still_answers(self):
        missing = metadata.PackageNotFoundError("agent-desktop")
        with mock.patch.object(metadata, "version", side_effect=missing):
            self.assertIn("unknown", printed.version())


if __name__ == "__main__":
    unittest.main()
