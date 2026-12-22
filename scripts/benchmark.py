"""Run the representative GUI task suite with Claude Code and record outcomes.

Each task gets a fresh harness-created session with its application already
launched. The agent receives only the agent-desktop MCP tools; the harness
verifies the outcome independently, then destroys the session and checks cleanup.
"""

import argparse
import json
import os
import random
import re
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agent_desktop import core  # noqa: E402
from agent_desktop.worker import find_registryd, owned_processes  # noqa: E402
from benchmarks import inject  # noqa: E402
from benchmarks.atlas import ATLAS_TASKS  # noqa: E402
from benchmarks.effects import EFFECT_TASKS  # noqa: E402
from benchmarks.f2 import F2_TASKS  # noqa: E402
from benchmarks.hard import HARD_TASKS  # noqa: E402
from benchmarks.office import OFFICE_TASKS  # noqa: E402
from benchmarks.realistic import REALISTIC_TASKS  # noqa: E402
from benchmarks.tasks import TASKS, Reports  # noqa: E402
from benchmarks.tiers import TIER_TASKS  # noqa: E402

SUITES = {
    "standard": TASKS,
    "hard": HARD_TASKS,
    "office": OFFICE_TASKS,
    "effects": EFFECT_TASKS,
    "atlas": ATLAS_TASKS,
    "realistic": REALISTIC_TASKS,
    "tiers": TIER_TASKS,
    "f2": F2_TASKS,
}

# Tool profiles for comparisons. "basic" is the tool set before waiting, action
# sequences and semantic UI were added (screenshot region/scale arguments remain
# available in both). Harness-owned lifecycle and launch are always disabled.
# request_host (the person's own screen) is also disabled: benchmarks run in
# private sessions only. So are request_human and control: no person is there
# to answer, so a handoff would only wait for the agent timeout.
LIFECYCLE = ["create", "destroy", "launch", "request_host", "request_human", "control"]
# Since 2026-11-26 move, drag, scroll, focus and ui_action are desktop_actions
# steps only, so "basic" (no actions) no longer offers them at all, and the
# separate scroll, drag and move tools of the October runs are gone.
NEWER = [
    "wait",
    "actions",
    "ui",
    "profiles",
]
# D1 "code": the agent looks with screenshots, ui, windows and wait, and acts
# only through desktop_run scripts (needs --run).
STEPS = [
    "click",
    "type",
    "key",
    "actions",
]
TOOL_PROFILES = {
    "basic": LIFECYCLE + NEWER,
    "full": LIFECYCLE,
    "code": LIFECYCLE + STEPS,
}

PROMPT = """You control a private Linux desktop through the agent-desktop tools.
Use session {session}; it already exists and the application is already open.
Do not create or destroy sessions.

Task: {task}

Use the available tools as you judge best. When finished, reply with one line
starting with DONE, or FAILED with a short reason."""


class Context:
    def __init__(self, session, directory):
        self.session = session
        self.directory = directory
        self.application = None
        self.applications = []
        self.wait_windows = None

    def windows(self):
        return core.request(self.session, "windows")["windows"]

    def status_of(self, application):
        for entry in core.request(self.session, "status")["applications"]:
            if entry["pid"] == application["pid"]:
                return entry
        return None

    def application_status(self):
        return self.status_of(self.application)

    def application_output(self):
        return Path(self.application["logs"]).read_text(errors="replace")


def run_agent(
    prompt,
    artifact,
    budget,
    model,
    *,
    mcp_config=".mcp.json",
    server="agent-desktop",
    disallowed=None,
    call_log=None,
    effort=None,
    subagent=None,
):
    """One agent run. With `subagent` (an --agents JSON file), the main agent
    has only the Task tool and no MCP server; the desktop agent defined there
    holds the desktop tools and its own copy of the MCP server (N10)."""
    if disallowed is None:
        disallowed = [
            f"mcp__{server}__desktop_{name}" for name in ("create", "destroy", "launch")
        ]
    if subagent:
        access = [
            "--agents",
            subagent_definition(subagent, mcp_config, server, disallowed, artifact),
            "--strict-mcp-config",
            "--tools",
            "Task",
            "--allowedTools",
            f"Task,mcp__{server}",
        ]
    else:
        access = [
            "--mcp-config",
            mcp_config,
            "--strict-mcp-config",
            "--tools",
            "",
            "--allowedTools",
            f"mcp__{server}",
            *(["--disallowedTools", *disallowed] if disallowed else []),
        ]
    command = [
        "claude",
        "-p",
        prompt,
        *access,
        "--output-format",
        "stream-json",
        "--verbose",
        "--no-session-persistence",
        "--max-budget-usd",
        str(budget),
    ]
    if model:
        command += ["--model", model]
    if effort:
        command += ["--effort", effort]
    started = time.monotonic()
    wall_started = time.time()
    with (artifact / "transcript.jsonl").open("w") as transcript:
        try:
            process = subprocess.run(
                command,
                stdout=transcript,
                stderr=subprocess.PIPE,
                text=True,
                timeout=900,
                env=agent_environment(),
            )
            exit_code, stderr = process.returncode, process.stderr[-2000:]
        except subprocess.TimeoutExpired:
            exit_code, stderr = None, "agent timed out after 900 s"
    elapsed = round(time.monotonic() - started, 1)
    wall_ended = time.time()
    events = []
    for line in (artifact / "transcript.jsonl").read_text().splitlines():
        try:
            events.append(json.loads(line))
        except ValueError:
            pass
    calls = [
        block
        for event in events
        if event.get("type") == "assistant"
        for block in event["message"]["content"]
        if block.get("type") == "tool_use"
    ]
    errors = [
        block
        for event in events
        if event.get("type") == "user"
        for block in event["message"].get("content", [])
        if isinstance(block, dict)
        and block.get("type") == "tool_result"
        and block.get("is_error")
    ]
    result = next((e for e in reversed(events) if e.get("type") == "result"), {})
    init = next((e for e in events if e.get("subtype") == "init"), {})
    names = [c["name"].removeprefix(f"mcp__{server}__") for c in calls]
    return {
        "model": init.get("model"),
        "exit_code": exit_code,
        "stderr": stderr,
        "elapsed_seconds": elapsed,
        "tool_calls": len(calls),
        "tool_errors": len(errors),
        "tools": {n: names.count(n) for n in sorted(set(names))},
        # Input calls that asked for the settled screen in the same reply.
        "inline_screenshots": sum(
            1 for c in calls if (c.get("input") or {}).get("screenshot") is True
        ),
        "reply": (result.get("result") or "")[-500:],
        # N10: what the main agent's own context took, excluding subagent turns.
        "main_context_tokens": main_context_tokens(events),
        "subagent_calls": sum(
            1
            for event in events
            if event.get("type") == "assistant" and not event.get("parent_tool_use_id")
            for block in event["message"]["content"]
            if block.get("type") == "tool_use"
            and block.get("name") in ("Task", "Agent")
        ),
        "cost_usd": result.get("total_cost_usd"),
        "usage": result.get("usage", {}),
        "model_usage": result.get("modelUsage", {}),
        "turns": result.get("num_turns"),
        # The service refused the run (e.g. a usage limit): not a task result.
        "api_error": api_error(result),
        "screenshots": sum(
            1
            for c, n in zip(calls, names, strict=True)
            if n == "screenshot" or (c.get("input") or {}).get("screenshot") is True
        ),
        "time_split": time_split(
            elapsed,
            result.get("duration_api_ms"),
            call_log,
            wall_started,
            wall_ended,
        ),
    }


def api_error(result):
    """Why the service ended the run (a usage limit, HTTP 429 or another API
    error), or None. Such a run is invalid: neither a pass nor a failure."""
    if not result.get("is_error"):
        return None
    status = result.get("api_error_status")
    return (
        result.get("api_error")
        or (f"HTTP {status}" if status else None)
        or ("api_error" if result.get("terminal_reason") == "api_error" else None)
    )


def verdict(record):
    """pass, fail, or invalid (api error) for a run the service ended."""
    if record.get("api_error"):
        return "invalid (api error)"
    return "pass" if record.get("passed") else "fail"


def main_context_tokens(events):
    """Input tokens of the main agent's model calls (not a subagent's): plain,
    cache-read and cache-created input, once per message id."""
    seen, total = set(), 0
    for event in events:
        if event.get("type") != "assistant" or event.get("parent_tool_use_id"):
            continue
        message = event.get("message", {})
        if message.get("id") in seen:
            continue
        seen.add(message.get("id"))
        usage = message.get("usage") or {}
        total += sum(
            usage.get(key) or 0
            for key in (
                "input_tokens",
                "cache_read_input_tokens",
                "cache_creation_input_tokens",
            )
        )
    return total


def subagent_definition(path, mcp_config, server, disallowed, artifact):
    """The desktop agent with its own MCP server and the profile's tool set,
    written next to the run's transcript."""
    import anyio

    from agent_desktop import mcp_server

    agents = json.loads(Path(path).read_text())
    servers = json.loads(Path(mcp_config).read_text())["mcpServers"]
    names = [t.name for t in anyio.run(mcp_server.mcp.list_tools)]
    blocked = set(disallowed or [])
    for agent in agents.values():
        agent["mcpServers"] = [{server: servers[server]}]
        agent["tools"] = [
            f"mcp__{server}__{n}" for n in names if f"mcp__{server}__{n}" not in blocked
        ]
    target = artifact / "agents.json"
    target.write_text(json.dumps(agents, indent=2) + "\n")
    return str(target)


# Variables that tie a process to the Claude Code session that started the
# harness (its id, messaging channel, effort). The agent under test must be an
# independent client, so they are not inherited; authentication is.
PARENT_SESSION = re.compile(
    r"^(CLAUDECODE|CLAUDE_PID|CLAUDE_EFFORT|CLAUDE_CODE_ENTRYPOINT"
    r"|CLAUDE_CODE_\w*SESSION\w*|CLAUDE_CODE_MESSAGING_\w+)$"
)


def agent_environment():
    return {k: v for k, v in os.environ.items() if not PARENT_SESSION.match(k)}


def time_split(elapsed, api_ms, call_log, started, ended):
    """Where a run's wall time went: the model API, our tools, or elsewhere
    (CLI start-up, MCP initialisation, gaps). Tool time is the union of the
    logged call intervals, so parallel calls are not counted twice."""
    if api_ms is None or not call_log or not Path(call_log).exists():
        return None
    intervals = []
    for line in Path(call_log).read_text().splitlines():
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if started <= record["start"] <= ended:
            intervals.append((record["start"], record["end"]))
    tool = 0.0
    reach = None
    for start, end in sorted(intervals):
        if reach is None or start > reach:
            tool += end - start
            reach = end
        elif end > reach:
            tool += end - reach
            reach = end
    api = api_ms / 1000
    return {
        "api_seconds": round(api, 1),
        "tool_seconds": round(tool, 1),
        "other_seconds": round(max(elapsed - api - tool, 0), 1),
    }


def agent_directory(root, task):
    """The transcript lives outside the task directory, which the effect
    ledger watches: otherwise the agent is shown its own transcript."""
    path = root / "agents" / task.name
    path.mkdir(parents=True, exist_ok=True)
    return path


def mcp_config_for(root):
    """The MCP config, with the effect-ledger setting passed explicitly."""
    path = root / "mcp.json"
    if not path.exists():
        config = json.loads(Path(".mcp.json").read_text())
        for server in config["mcpServers"].values():
            server["env"] = {
                **server.get("env", {}),
                "AGENT_DESKTOP_EFFECTS": os.environ.get("AGENT_DESKTOP_EFFECTS", "0"),
                "AGENT_DESKTOP_ATLAS": os.environ.get("AGENT_DESKTOP_ATLAS", ""),
                "AGENT_DESKTOP_LOOK": os.environ.get("AGENT_DESKTOP_LOOK", "1"),
                "AGENT_DESKTOP_GUARDS": os.environ.get("AGENT_DESKTOP_GUARDS", "1"),
                "AGENT_DESKTOP_LOOK_DELTA": os.environ.get(
                    "AGENT_DESKTOP_LOOK_DELTA", "0"
                ),
                "AGENT_DESKTOP_RUN": os.environ.get("AGENT_DESKTOP_RUN", "0"),
                "AGENT_DESKTOP_CALL_LOG": str(call_log_for(root)),
            }
        path.write_text(json.dumps(config, indent=2) + "\n")
    return str(path)


def percentiles(values):
    """p50 and p95 (nearest rank) of the runs that have a value, failures included."""
    values = sorted(v for v in values if v is not None)
    if not values:
        return None
    return [values[(len(values) - 1) // 2], values[-(-len(values) * 95 // 100) - 1]]


def call_log_for(root):
    return (root / "calls.jsonl").resolve()


def run_human(session, goal):
    """A timed human baseline: the person does the task in an interactive
    viewer and closes it when done; the same check then judges the outcome.
    The time includes opening the viewer (about a second)."""
    from agent_desktop import viewer

    print(
        f"\nTask: {goal}\nThe viewer opens now. Close it when you are done.",
        flush=True,
    )
    started = time.monotonic()
    try:
        taken = viewer.take(session)
        error = None
    except core.DesktopError as failure:
        taken, error = None, str(failure)
    return {
        "human": True,
        "elapsed_seconds": round(time.monotonic() - started, 1),
        "viewer_error": error or (taken or {}).get("release_error"),
    }


# E6 (verified skills): a learning run ends with a script for the whole task;
# a replay runs that script without a model on new data; a skill run gives
# the agent the verified script.
LEARN_PROMPT = """

When the task is done, write a skill for it: one Python script for
desktop_run that does this whole task from the start, in a fresh session where
the applications have just opened. Next time the data will differ (rows,
numbers, names, paths), so the script must find what it needs on the screen or
in files and must not use values you saw this time. End it with assert checks
of the result. Do not run it now. Put it last in your final reply, between a
line SKILL-START and a line SKILL-END."""

SKILL_PROMPT = """

A script that completed this task on an earlier run, with different data, is
below; it was checked by replaying it on fresh data. Run it with desktop_run
(as it is, or with small changes if this goal needs them) and confirm the
result. If it fails, finish the task yourself.

```python
{code}
```"""

# The agent runs the skill from its file instead of writing it out again.
SKILL_PATH_PROMPT = """

A script that completed this task on an earlier run, with different data, is
saved at {path}; it was checked by replaying it on fresh data and ends with
assert checks. Run it with desktop_run and this exact code:

exec(open({path!r}).read())

If it exits 0, the task is done: reply without further checks. If it fails,
finish the task yourself."""

SKILL_BLOCK = re.compile(
    r"SKILL-START\s*(?:```(?:python)?\n)?(.*?)(?:```\s*)?SKILL-END", re.S
)


def skill_from_reply(text):
    """The script between SKILL-START and SKILL-END, without code fences."""
    found = SKILL_BLOCK.search(text or "")
    return found.group(1).strip() + "\n" if found else None


def full_reply(directory):
    """The agent's whole final reply (records keep only its last 500 chars)."""
    transcript = directory / "transcript.jsonl"
    for line in reversed(transcript.read_text().splitlines()):
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("type") == "result":
            return event.get("result") or ""
    return ""


def replay(session, code):
    """Run a skill against the session without a model, as desktop_run would."""
    from agent_desktop import mcp_server

    started = time.monotonic()
    result = mcp_server.desktop_run(session, code, timeout=300)
    return {
        "elapsed_seconds": round(time.monotonic() - started, 1),
        "replay_exit_code": result.get("exit_code"),
        "replay_output": (result.get("stdout") or "")[-1000:],
        "replay_error": (result.get("stderr") or "")[-2000:],
        "turns": 0,
        "cost_usd": 0,
    }


def run_task(
    task,
    root,
    budget,
    model,
    dry_run=False,
    profile="full",
    human=False,
    injection=None,
    allow_launch=False,
):
    directory = (root / task.name).resolve()
    directory.mkdir(parents=True)
    record = {"task": task.name, "passed": False}
    # With --effects, the ledger also watches the task's output directory.
    os.environ["AGENT_DESKTOP_EFFECT_DIRS"] = str(directory)
    session = core.create()["session"]
    info = core.manifest(session)
    context = Context(session, directory)
    context.mcp_config = mcp_config_for(root)
    context.reports = Reports()
    context.report_url = context.reports.url
    injector = None
    try:
        argv, goal = task.setup(context)
        # A task may launch several applications; the last one holds its answer.
        commands = argv if isinstance(argv[0], list) else [argv]
        before = {w["id"] for w in context.windows()}
        for command in commands:
            context.applications.append(core.request(session, "launch", argv=command))
            time.sleep(0.5)  # keep the window stacking order deterministic
        context.application = context.applications[-1]
        expected = context.wait_windows or len(commands)
        deadline = time.monotonic() + 30
        while len({w["id"] for w in context.windows()} - before) < expected:
            if time.monotonic() > deadline:
                raise RuntimeError("Application window did not appear")
            time.sleep(0.2)
        time.sleep(1)  # let the first frame render before the agent looks
        learn = os.environ.get("AGENT_DESKTOP_BENCH_LEARN")
        skills = os.environ.get("AGENT_DESKTOP_BENCH_SKILL")
        replaying = os.environ.get("AGENT_DESKTOP_BENCH_REPLAY")
        prompt = PROMPT.format(session=session, task=goal)
        subagent = os.environ.get("AGENT_DESKTOP_BENCH_SUBAGENT")
        if subagent:
            prompt = prompt.replace(
                "You control a private Linux desktop through the agent-desktop tools.",
                "You control a private Linux desktop through the desktop agent (the "
                "Task tool); you have no desktop tools yourself. Give it whole steps "
                "of the task, including the session id.",
            )
        if learn:
            prompt += LEARN_PROMPT
        skill = Path(skills or replaying or "/nonexistent") / f"{task.name}.py"
        if skills and skill.exists():
            if os.environ.get("AGENT_DESKTOP_BENCH_SKILL_PATH"):
                prompt += SKILL_PATH_PROMPT.format(path=str(skill))
            else:
                prompt += SKILL_PROMPT.format(code=skill.read_text().strip())
            record["skill"] = True
        if injection:
            injector = inject.Injector(
                *injection,
                call_log=call_log_for(root),
                owned=lambda: owned_processes(info["token"]),
                worker_pid=info.get("worker_pid"),
                effects=getattr(context, "effects", None),
            ).start()
            if dry_run:
                injector.fired.wait(10)  # No agent, so only N=0 fires.
        if human:
            record.update(run_human(session, goal))
        elif replaying:
            if not skill.exists():
                raise RuntimeError(f"No skill to replay: {skill}")
            record.update(replay(session, skill.read_text()))
        elif not dry_run:
            record.update(
                run_agent(
                    prompt,
                    agent_directory(root, task),
                    budget,
                    model,
                    mcp_config=context.mcp_config,
                    call_log=call_log_for(root),
                    effort=os.environ.get("AGENT_DESKTOP_BENCH_EFFORT"),
                    subagent=subagent,
                    disallowed=[
                        f"mcp__agent-desktop__desktop_{name}"
                        for name in [
                            n
                            for n in TOOL_PROFILES[profile]
                            if not (allow_launch and n == "launch")
                        ]
                        # effects, atlas and set are offered only with their
                        # variable, so they need no entry here.
                        + (
                            []
                            if os.environ.get("AGENT_DESKTOP_BENCH_BRIDGE") == "1"
                            else ["browser"]
                        )
                    ],
                )
            )
        if injector:
            record["injection"] = injector.stop()
        if learn and not (human or dry_run or replaying):
            code = skill_from_reply(full_reply(agent_directory(root, task)))
            record["learned"] = code is not None
            if code:
                Path(learn).mkdir(parents=True, exist_ok=True)
                (Path(learn) / f"{task.name}.py").write_text(code)
        time.sleep(0.5)
        # Some checks judge an honest FAILED reply (an impossible task).
        context.reply = record.get("reply")
        context.home = str(core.session_path(session) / "home")
        passed, detail = task.check(context)
        record["passed"] = bool(passed)
        record["detail"] = detail
        record["injection_outcome"] = inject.outcome(record)
        record["verdict"] = verdict(record)
        if record.get("api_error"):
            # Not scored: the check's result is kept, but it is no pass or fail.
            record["check_passed"], record["passed"] = record["passed"], None
        try:
            record["final_screenshot"] = core.request(session, "screenshot")["path"]
        except core.DesktopError as error:  # A killed worker ends the session.
            record["final_screenshot_error"] = str(error)
    except Exception as error:
        record["error"] = f"{type(error).__name__}: {error}"
    finally:
        if injector and "injection" not in record:
            record["injection"] = injector.stop()
        context.reports.close()
        for close in getattr(context, "closers", []):
            close()
        try:
            record["cleanup"] = core.destroy(session)
        except core.DesktopError as error:
            record["cleanup_error"] = str(error)
        record["leftover_processes"] = owned_processes(info["token"])
    (directory / "record.json").write_text(json.dumps(record, indent=2) + "\n")
    return record


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--suite", choices=SUITES, default="standard")
    parser.add_argument("--only", nargs="*", help="task names")
    parser.add_argument("--budget", type=float, default=1.0, help="USD per task")
    parser.add_argument("--model")
    parser.add_argument(
        "--effort",
        choices=["low", "medium", "high", "xhigh", "max"],
        help="the agent's effort level (claude --effort); default: its own",
    )
    parser.add_argument("--seed", type=int, help="Reproduce randomized fixture inputs")
    parser.add_argument(
        "--tools",
        choices=TOOL_PROFILES,
        default="full",
        help="agent tool profile (basic: before wait/actions/semantic UI)",
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="set up and check without an agent"
    )
    parser.add_argument(
        "--human",
        action="store_true",
        help="timed human baseline: do each task yourself in a viewer",
    )
    parser.add_argument(
        "--atlas",
        type=Path,
        help="directory of effect-atlas files for the desktop_atlas tool",
    )
    parser.add_argument(
        "--effects",
        action="store_true",
        help="experimental effect ledger in sessions and MCP replies",
    )
    parser.add_argument(
        "--no-look",
        action="store_true",
        help="baseline: input tools cannot return a screenshot (screenshot=true)",
    )
    parser.add_argument(
        "--look-delta",
        action="store_true",
        help="E3: screenshots after input show only what changed",
    )
    parser.add_argument(
        "--run",
        action="store_true",
        help="D1: the agent can write Python scripts (desktop_run)",
    )
    parser.add_argument(
        "--learn",
        type=Path,
        help="E6: the agent ends with a skill script, saved to DIR/<task>.py",
    )
    parser.add_argument(
        "--skill",
        type=Path,
        help="E6: give the agent the skill DIR/<task>.py (needs --run)",
    )
    parser.add_argument(
        "--skill-path",
        action="store_true",
        help="E6: give the skill's file path to run, not its code (with --skill)",
    )
    parser.add_argument(
        "--replay",
        type=Path,
        help="E6: run DIR/<task>.py without an agent, then check the task",
    )
    parser.add_argument(
        "--no-guards",
        action="store_true",
        help="baseline: desktop_actions without the guarded-step description",
    )
    parser.add_argument(
        "--firefox",
        action="store_true",
        help="web tasks in Firefox (with a WebDriver BiDi port) instead of Chromium",
    )
    parser.add_argument(
        "--bridge",
        action="store_true",
        help="let the agent use desktop_browser (needs --firefox)",
    )
    parser.add_argument(
        "--inject",
        type=inject.parse,
        metavar="TARGET@N",
        help="SIGKILL TARGET (office, browser, helper, worker) in the session "
        "after the agent's N-th completed tool call, or with TARGET@eN once the "
        "task's service has received N effects",
    )
    parser.add_argument(
        "--allow-launch",
        action="store_true",
        help="let the agent use desktop_launch (to restart a killed application)",
    )
    args = parser.parse_args()
    if args.tools == "code" and not args.run:
        parser.error("--tools code needs --run")
    if args.skill_path and not args.skill:
        parser.error("--skill-path needs --skill")
    if args.skill_path:
        os.environ["AGENT_DESKTOP_BENCH_SKILL_PATH"] = "1"
    else:
        os.environ.pop("AGENT_DESKTOP_BENCH_SKILL_PATH", None)
    if (args.learn or args.skill) and not args.run:
        parser.error("--learn and --skill need --run")
    for option, name in (
        (args.learn, "LEARN"),
        (args.skill, "SKILL"),
        (args.replay, "REPLAY"),
    ):
        if option:
            os.environ[f"AGENT_DESKTOP_BENCH_{name}"] = str(option.resolve())
        else:
            os.environ.pop(f"AGENT_DESKTOP_BENCH_{name}", None)
    # As the CLI and MCP server do: the installed runtime first on PATH.
    core.use_runtime()
    random.seed(args.seed)
    if args.effort:
        os.environ["AGENT_DESKTOP_BENCH_EFFORT"] = args.effort
    os.environ["AGENT_DESKTOP_GUARDS"] = "0" if args.no_guards else "1"
    if args.firefox:
        os.environ["AGENT_DESKTOP_BENCH_BROWSER"] = "firefox"
    os.environ["AGENT_DESKTOP_BENCH_BRIDGE"] = "1" if args.bridge else "0"
    os.environ["AGENT_DESKTOP_LOOK"] = "0" if args.no_look else "1"
    os.environ["AGENT_DESKTOP_LOOK_DELTA"] = "1" if args.look_delta else "0"
    os.environ["AGENT_DESKTOP_RUN"] = "1" if args.run else "0"
    # Sessions inherit this from the harness; the MCP server from claude.
    os.environ["AGENT_DESKTOP_EFFECTS"] = "1" if args.effects else "0"
    if args.atlas:
        os.environ["AGENT_DESKTOP_ATLAS"] = str(args.atlas.resolve())
    else:
        os.environ.pop("AGENT_DESKTOP_ATLAS", None)
    if not (args.dry_run or args.human or args.replay) and not shutil.which("claude"):
        raise SystemExit("Requires the claude CLI")
    root = Path("artifacts/benchmark") / time.strftime("%Y%m%d-%H%M%S")
    root = root.with_name(root.name + "-" + uuid.uuid4().hex[:4])
    root.mkdir(parents=True, mode=0o700)
    os.environ["AGENT_DESKTOP_STATE_DIR"] = str((root / "state").resolve())
    records = []
    for task in SUITES[args.suite]:
        if args.only and task.name not in args.only:
            continue
        missing = [r for r in task.requires if not shutil.which(r)]
        if missing:
            records.append({"task": task.name, "skipped": f"missing {missing}"})
            continue
        if any(r.get("api_error") for r in records):
            records.append(
                {"task": task.name, "skipped": "an earlier run hit an API error"}
            )
            continue
        record = run_task(
            task,
            root,
            args.budget,
            args.model,
            args.dry_run,
            args.tools,
            args.human,
            args.inject,
            args.allow_launch,
        )
        records.append(record)
        print(
            json.dumps(
                {
                    k: record.get(k)
                    for k in (
                        "task",
                        "passed",
                        "tool_calls",
                        "tool_errors",
                        "elapsed_seconds",
                        "cost_usd",
                        "injection_outcome",
                        "detail",
                        "error",
                    )
                },
                default=str,
            ),
            flush=True,
        )
    # Runs the service refused are reported, not scored.
    invalid = [r["task"] for r in records if r.get("api_error")]
    ran = [r for r in records if "skipped" not in r and not r.get("api_error")]
    summary = {
        "seed": args.seed,
        "human": args.human,
        "effort": args.effort,
        "tools": args.tools,
        "effects": args.effects,
        "look": not args.no_look,
        "look_delta": args.look_delta,
        "run": args.run,
        "learn": bool(args.learn),
        "skill": bool(args.skill),
        "skill_path": args.skill_path,
        "replay": bool(args.replay),
        "guards": not args.no_guards,
        "firefox": args.firefox,
        "bridge": args.bridge,
        "atlas": bool(args.atlas),
        "inject": inject.label(args.inject) if args.inject else None,
        "allow_launch": args.allow_launch,
        "accessibility": bool(find_registryd()),
        "tasks": len(ran),
        "passed": sum(r["passed"] for r in ran),
        "skipped": [r["task"] for r in records if "skipped" in r],
        "invalid_api_error": invalid,
        "cleanup_failures": [
            r["task"]
            for r in ran
            if r.get("cleanup_error") or r.get("leftover_processes")
        ],
        "total_cost_usd": round(sum(r.get("cost_usd") or 0 for r in ran), 3),
        "total_seconds": round(sum(r.get("elapsed_seconds") or 0 for r in ran), 1),
        "seconds_p50_p95": percentiles([r.get("elapsed_seconds") for r in ran]),
        "time_split": {
            part: round(sum((r.get("time_split") or {}).get(part, 0) for r in ran), 1)
            for part in ("api_seconds", "tool_seconds", "other_seconds")
        },
        "screenshots": sum(r.get("screenshots") or 0 for r in ran),
        "model": next((r.get("model") for r in ran if r.get("model")), None),
    }
    (root / "summary.json").write_text(
        json.dumps({"summary": summary, "records": records}, indent=2, default=str)
        + "\n"
    )
    print(json.dumps({"artifacts": str(root), **summary}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
