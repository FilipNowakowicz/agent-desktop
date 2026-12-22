"""Two MCP servers, one person's screen: each needs its own approval.

A private headless session stands in for the person's desktop, and the
notification is off, so neither the real screen nor a real prompt is involved.
"""

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from agent_desktop import core


@unittest.skipUnless(
    all(shutil.which(t) for t in ("labwc", "grim", "dbus-daemon")),
    "desktop tools unavailable",
)
class TwoAgentsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="desktop-two-")
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        (root / "runtime").mkdir(mode=0o700)
        environment = {
            "AGENT_DESKTOP_STATE_DIR": str(root / "state"),
            "XDG_RUNTIME_DIR": str(root / "runtime"),
            "AGENT_DESKTOP_HOST_NOTIFY": "0",
            "MOZ_APP_DATA": str(root / "no-firefox"),
            # Both claim the same controller id; that must not matter.
            "AGENT_DESKTOP_CONTROLLER": "agent",
        }
        patch = mock.patch.dict(os.environ, environment)
        patch.start()
        self.addCleanup(patch.stop)
        os.environ.pop("HYPRLAND_INSTANCE_SIGNATURE", None)
        os.environ.pop("AGENT_DESKTOP_HOST_APPROVAL", None)
        person = core.create()["session"]
        self.addCleanup(core.destroy, person)
        self.addCleanup(core.stop_host)
        os.environ["WAYLAND_DISPLAY"] = core.manifest(person)["wayland_display"]

    def server(self):
        return stdio_client(
            StdioServerParameters(
                command=sys.executable,
                args=["-m", "agent_desktop.mcp_server"],
                env=dict(os.environ),
            )
        )

    async def ask(self, client, answer):
        """Request the screen while the person gives `answer` to that request."""
        import asyncio

        asking = asyncio.create_task(
            client.call_tool("desktop_request_host", {"reason": "Same", "minutes": 2})
        )
        path = core.state_root() / core.HOST_REQUEST
        for _ in range(200):
            if path.exists() or asking.done():
                break
            await asyncio.sleep(0.05)
        self.assertFalse(asking.done(), "answered without asking the person")
        await asyncio.sleep(0.3)
        given = core.answer_host(answer)
        return given, await asking

    async def test_each_agent_needs_its_own_approval(self):
        async with (
            self.server() as one,
            self.server() as two,
            ClientSession(*one) as first,
            ClientSession(*two) as second,
        ):
            await first.initialize()
            await second.initialize()

            async def works(client, session):
                reply = await client.call_tool("desktop_windows", {"session": session})
                return not reply.isError

            _, reply = await self.ask(first, True)
            self.assertFalse(reply.isError, reply.content)
            self.assertNotIn("host_key", reply.content[0].text)
            session = json.loads(reply.content[0].text)["session"]
            self.assertTrue(await works(first, session))
            self.assertFalse(await works(second, session))
            refused = await second.call_tool("desktop_destroy", {"session": session})
            self.assertTrue(refused.isError)

            # Declined: the second gets nothing and the first carries on.
            given, reply = await self.ask(second, False)
            self.assertTrue(reply.isError)
            self.assertTrue(await works(first, session))

            # Allowed: the screen moves to the second agent.
            given, reply = await self.ask(second, True)
            self.assertEqual(given["ends_session"], session)
            self.assertFalse(reply.isError, reply.content)
            result = json.loads(reply.content[0].text)
            self.assertEqual(result["ended_session"], session)
            self.assertTrue(await works(second, result["session"]))
            self.assertFalse(await works(first, session))
            self.assertFalse(await works(first, result["session"]))

            again = await second.call_tool("desktop_request_host", {"reason": "More"})
            self.assertEqual(
                json.loads(again.content[0].text)["approved"], "already running"
            )
            ended = await second.call_tool(
                "desktop_destroy", {"session": result["session"]}
            )
            self.assertFalse(ended.isError, ended.content)


if __name__ == "__main__":
    unittest.main()
