"""Exercise the real stdio transport, image blocks and desktop tools."""

import asyncio
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from agent_desktop import core
from agent_desktop.worker import owned_processes


@unittest.skipUnless(
    all(shutil.which(t) for t in ("labwc", "grim", "foot", "dbus-daemon")),
    "desktop tools unavailable",
)
class MCPTests(unittest.IsolatedAsyncioTestCase):
    async def test_stdio_desktop_round_trip(self):
        with tempfile.TemporaryDirectory(prefix="desktop-mcp-test-") as directory:
            root = Path(directory)
            (root / "runtime").mkdir(mode=0o700)
            environment = os.environ.copy()
            environment["AGENT_DESKTOP_STATE_DIR"] = str(root / "state")
            environment["XDG_RUNTIME_DIR"] = str(root / "runtime")
            params = StdioServerParameters(
                command=sys.executable,
                args=["-m", "agent_desktop.mcp_server"],
                env=environment,
            )
            session_id = None
            async with (
                stdio_client(params) as (read, write),
                ClientSession(read, write) as client,
            ):
                initialized = await client.initialize()
                self.assertIn("desktop_request_human", initialized.instructions)
                tools = await client.list_tools()
                names = {tool.name for tool in tools.tools}
                self.assertIn("desktop_screenshot", names)
                self.assertLessEqual(
                    {"desktop_request_human", "desktop_control"}, names
                )
                # Only the person can hand control back.
                self.assertNotIn("desktop_release", names)
                # Folded into other tools or opt-in (tool-surface review, 2026-11-26).
                self.assertFalse(
                    {
                        "desktop_list",
                        "desktop_logs",
                        "desktop_focus",
                        "desktop_move",
                        "desktop_drag",
                        "desktop_scroll",
                        "desktop_ui_action",
                        "desktop_check",
                        "desktop_operation",
                        "desktop_atlas",
                        "desktop_set",
                        "desktop_effects",
                    }
                    & names
                )
                unknown = await client.call_tool(
                    "desktop_type", {"session": "0" * 12, "text": "never delivered"}
                )
                self.assertTrue(unknown.isError)
                created = await client.call_tool("desktop_create", {})
                self.assertFalse(created.isError)
                session_id = json.loads(created.content[0].text)["session"]
                try:
                    # A long wait must not block other requests to the server.
                    waiting = asyncio.create_task(
                        client.call_tool(
                            "desktop_wait", {"session": session_id, "seconds": 2}
                        )
                    )
                    await asyncio.sleep(0.2)
                    started = asyncio.get_running_loop().time()
                    listed = await client.call_tool("desktop_status", {})
                    self.assertFalse(listed.isError)
                    self.assertIn(
                        session_id,
                        [
                            entry["session"]
                            for entry in json.loads(listed.content[0].text)["sessions"]
                        ],
                    )
                    self.assertLess(asyncio.get_running_loop().time() - started, 1.5)
                    self.assertFalse(waiting.done())
                    self.assertFalse((await waiting).isError)
                    fixture = root / "fixture"
                    fixture.mkdir()
                    script = (
                        Path(__file__).resolve().parents[1] / "scripts/m0_terminal.py"
                    )
                    launched = await client.call_tool(
                        "desktop_launch",
                        {
                            "session": session_id,
                            "argv": [
                                "foot",
                                "--config=/dev/null",
                                "--window-size-pixels=800x500",
                                "--title=MCP fixture",
                                sys.executable,
                                str(script),
                                str(fixture),
                            ],
                        },
                    )
                    self.assertFalse(launched.isError)
                    for _ in range(100):
                        if (fixture / "ready").exists():
                            break
                        await asyncio.sleep(0.05)
                    self.assertTrue((fixture / "ready").exists())
                    await asyncio.sleep(0.4)
                    screenshot = await client.call_tool(
                        "desktop_screenshot", {"session": session_id}
                    )
                    self.assertFalse(screenshot.isError)
                    images = [
                        block for block in screenshot.content if block.type == "image"
                    ]
                    self.assertEqual(len(images), 1)
                    self.assertTrue(
                        base64.b64decode(images[0].data).startswith(
                            b"\x89PNG\r\n\x1a\n"
                        )
                    )
                    text = await client.call_tool(
                        "desktop_type", {"session": session_id, "text": "MCP café λ"}
                    )
                    self.assertFalse(text.isError)
                    key = await client.call_tool(
                        "desktop_key",
                        {"session": session_id, "key": "Return", "screenshot": True},
                    )
                    self.assertFalse(key.isError)
                    # Act and observe: the settled screen comes in the same reply.
                    looked = json.loads(key.content[0].text)
                    self.assertTrue(looked["delivered"])
                    self.assertIn(
                        looked["screenshot"]["settled"], ("quiet", "changing")
                    )
                    self.assertEqual(
                        [block.type for block in key.content], ["text", "image"]
                    )
                    # Screens on the way come in step order, before the final one.
                    steps = await client.call_tool(
                        "desktop_actions",
                        {
                            "session": session_id,
                            "actions": [
                                {"action": "screenshot"},
                                {"action": "move", "x": 5, "y": 5},
                                {"action": "screenshot", "scale": 0.5},
                                {"action": "focus", "window": "w999"},
                            ],
                            "screenshot": True,
                        },
                    )
                    self.assertFalse(steps.isError)
                    self.assertEqual(
                        [block.type for block in steps.content],
                        ["text", "image", "image", "image"],
                    )
                    ran = json.loads(steps.content[0].text)
                    self.assertEqual(ran["stopped"]["step"], 3)
                    shown = [*ran["screenshots"], ran["screenshot"]]
                    self.assertEqual([s.get("image") for s in shown], [1, 2, None])
                    self.assertEqual(
                        ["observation" in s for s in shown], [False, False, True]
                    )
                    for entry, block in zip(shown, steps.content[1:], strict=True):
                        self.assertEqual(
                            base64.b64decode(block.data),
                            Path(entry["path"]).read_bytes(),
                        )
                    # The server acts as one controller and holds the lease.
                    status = await client.call_tool(
                        "desktop_status", {"session": session_id}
                    )
                    lease = json.loads(status.content[0].text)["lease"]
                    self.assertTrue(lease["holder"].startswith("mcp-"), lease)
                    with_logs = await client.call_tool(
                        "desktop_status", {"session": session_id, "logs": True}
                    )
                    with_logs = json.loads(with_logs.content[0].text)
                    self.assertEqual(with_logs["status"], "ready")
                    self.assertIsInstance(with_logs["logs"], dict)
                    self.assertTrue(with_logs["logs"], with_logs)
                    for _ in range(100):
                        if (fixture / "mouse-ready").exists():
                            break
                        await asyncio.sleep(0.05)
                    self.assertEqual((fixture / "typed.txt").read_text(), "MCP café λ")
                    half = await client.call_tool(
                        "desktop_screenshot", {"session": session_id, "scale": 0.5}
                    )
                    half = json.loads(half.content[0].text)
                    click = await client.call_tool(
                        "desktop_click",
                        {
                            "session": session_id,
                            "x": half["width"] // 2,
                            "y": half["height"] // 2,
                            "observation": half["observation"],
                            "screenshot": True,
                        },
                    )
                    self.assertFalse(click.isError)
                    # The settled screen comes at the scale it was planned from.
                    clicked = json.loads(click.content[0].text)["screenshot"]
                    self.assertEqual(clicked["scale"], 0.5)
                    self.assertEqual(clicked["width"], half["width"])
                    for _ in range(100):
                        if (fixture / "mouse.json").exists():
                            break
                        await asyncio.sleep(0.05)
                    self.assertEqual(
                        json.loads((fixture / "mouse.json").read_text())["button"], 0
                    )
                    result = await client.call_tool(
                        "desktop_destroy", {"session": session_id}
                    )
                    self.assertFalse(result.isError)
                    self.assertTrue(
                        json.loads(result.content[0].text)["runtime_removed"]
                    )
                    # Logs stay readable after the session stops.
                    stopped = await client.call_tool(
                        "desktop_status", {"session": session_id, "logs": True}
                    )
                    self.assertFalse(stopped.isError)
                    stopped = json.loads(stopped.content[0].text)
                    self.assertIn("status_error", stopped)
                    self.assertTrue(stopped["logs"], stopped)
                    # Disconnecting an MCP client does not implicitly own session lifecycle.
                    created_again = await client.call_tool("desktop_create", {})
                    session_id = json.loads(created_again.content[0].text)["session"]
                except BaseException:
                    await client.call_tool("desktop_destroy", {"session": session_id})
                    raise
            previous = os.environ.get("AGENT_DESKTOP_STATE_DIR")
            os.environ["AGENT_DESKTOP_STATE_DIR"] = str(root / "state")
            try:
                self.assertEqual(core.request(session_id, "status")["status"], "ready")
                token = core.manifest(session_id)["token"]
                core.destroy(session_id)
                for _ in range(100):
                    if not owned_processes(token):
                        break
                    await asyncio.sleep(0.05)
                self.assertFalse(owned_processes(token))
            finally:
                if previous is None:
                    os.environ.pop("AGENT_DESKTOP_STATE_DIR", None)
                else:
                    os.environ["AGENT_DESKTOP_STATE_DIR"] = previous


@unittest.skipUnless(
    all(shutil.which(t) for t in ("labwc", "grim", "dbus-daemon")),
    "desktop tools unavailable",
)
class MCPCancelTests(unittest.IsolatedAsyncioTestCase):
    async def test_a_cancelled_call_gets_no_reply(self):
        # Claude Code closes the connection on a reply to a cancelled request.
        with tempfile.TemporaryDirectory(prefix="desktop-mcp-cancel-") as directory:
            root = Path(directory)
            (root / "runtime").mkdir(mode=0o700)
            environment = os.environ.copy()
            environment["AGENT_DESKTOP_STATE_DIR"] = str(root / "state")
            environment["XDG_RUNTIME_DIR"] = str(root / "runtime")
            environment["AGENT_DESKTOP_RUN"] = "1"
            server = await asyncio.create_subprocess_exec(
                sys.executable,
                "-m",
                "agent_desktop.mcp_server",
                env=environment,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
            seen = []

            async def send(message):
                server.stdin.write((json.dumps(message) + "\n").encode())
                await server.stdin.drain()

            async def reply(request_id):
                while True:
                    line = await asyncio.wait_for(server.stdout.readline(), 30)
                    message = json.loads(line)
                    seen.append(message)
                    if message.get("id") == request_id:
                        return message

            def call(request_id, name, arguments):
                return {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "method": "tools/call",
                    "params": {"name": name, "arguments": arguments},
                }

            try:
                await send(
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "initialize",
                        "params": {
                            "protocolVersion": "2025-06-18",
                            "capabilities": {},
                            "clientInfo": {"name": "test", "version": "0"},
                        },
                    }
                )
                await reply(1)
                await send({"jsonrpc": "2.0", "method": "notifications/initialized"})
                await send(call(2, "desktop_create", {}))
                created = await reply(2)
                session = json.loads(created["result"]["content"][0]["text"])
                session = session["session"]
                await send(call(3, "desktop_wait", {"session": session, "seconds": 3}))
                await asyncio.sleep(0.5)
                await send(
                    {
                        "jsonrpc": "2.0",
                        "method": "notifications/cancelled",
                        "params": {"requestId": 3, "reason": "test"},
                    }
                )
                # Past the end of the cancelled wait, the server still answers.
                await asyncio.sleep(4)
                # Cancel a real script job through MCP, not just its Python
                # API; the child must be reaped before cancellation settles.
                pid_file = root / "script-child"
                code = (
                    "import subprocess,sys,time\nfrom pathlib import Path\n"
                    "child = subprocess.Popen([sys.executable, '-c', "
                    "'import time; time.sleep(30)'])\n"
                    f"Path({str(pid_file)!r}).write_text(str(child.pid))\n"
                    "time.sleep(30)\n"
                )
                await send(call(5, "desktop_run", {"session": session, "code": code}))
                async with asyncio.timeout(10):
                    while not pid_file.exists():
                        await asyncio.sleep(0.02)
                pid = int(pid_file.read_text())
                await send(
                    {
                        "jsonrpc": "2.0",
                        "method": "notifications/cancelled",
                        "params": {"requestId": 5, "reason": "test cleanup"},
                    }
                )
                async with asyncio.timeout(5):
                    while Path(f"/proc/{pid}").exists():
                        await asyncio.sleep(0.02)
                await send(call(4, "desktop_destroy", {"session": session}))
                destroyed = await reply(4)
                self.assertNotIn("error", destroyed)
                self.assertNotIn(3, [message.get("id") for message in seen])
                self.assertNotIn(5, [message.get("id") for message in seen])
            finally:
                server.stdin.close()
                await server.wait()


class ToolSurfaceTests(unittest.TestCase):
    """The default tool list, and experiments offered only with their variable."""

    def listed(self, **variables):
        environment = {
            k: v
            for k, v in os.environ.items()
            if k
            not in ("AGENT_DESKTOP_ATLAS", "AGENT_DESKTOP_EFFECTS", "AGENT_DESKTOP_RUN")
        }
        environment.update(variables)
        code = (
            "import anyio, json\n"
            "from agent_desktop import mcp_server\n"
            "print(json.dumps(sorted(t.name for t in "
            "anyio.run(mcp_server.mcp.list_tools))))\n"
        )
        output = subprocess.run(
            [sys.executable, "-c", code],
            env=environment,
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        return set(json.loads(output))

    def test_default_tools(self):
        self.assertEqual(
            self.listed(),
            {
                f"desktop_{name}"
                for name in (
                    "actions",
                    "browser",
                    "click",
                    "control",
                    "create",
                    "destroy",
                    "key",
                    "launch",
                    "profiles",
                    "request_host",
                    "request_human",
                    "screenshot",
                    "status",
                    "type",
                    "ui",
                    "wait",
                    "windows",
                )
            },
        )

    def test_experiments_need_their_variable(self):
        self.assertLessEqual(
            {"desktop_atlas", "desktop_set"},
            self.listed(AGENT_DESKTOP_ATLAS="/nonexistent"),
        )
        self.assertIn("desktop_effects", self.listed(AGENT_DESKTOP_EFFECTS="1"))
        self.assertIn("desktop_run", self.listed(AGENT_DESKTOP_RUN="1"))
