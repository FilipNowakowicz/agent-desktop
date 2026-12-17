"""A handoff request tells the agent to show the take command first (no desktop)."""

import unittest
from unittest import mock

from agent_desktop import mcp_server


class HandoffTextTests(unittest.TestCase):
    def test_a_request_says_to_tell_the_user_before_waiting(self):
        reply = {"request": {"reason": "Sign in"}, "take_command": "take s1"}
        with mock.patch.object(mcp_server, "call", return_value=dict(reply)):
            result = mcp_server.desktop_request_human.__wrapped__(
                "s1", "Sign in", login=True
            )
        self.assertIn("end your turn", result["next"])
        self.assertIn("paste_command", result["next"])

    def test_a_withdrawal_carries_no_instruction(self):
        with mock.patch.object(mcp_server, "call", return_value={"request": None}):
            result = mcp_server.desktop_request_human.__wrapped__("s1", withdraw=True)
        self.assertNotIn("next", result)


if __name__ == "__main__":
    unittest.main()
