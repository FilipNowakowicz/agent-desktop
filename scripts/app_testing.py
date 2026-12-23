"""Can a fresh agent tell a broken application from its fixed version?

    uv run python -m scripts.app_testing prepare        # wrappers and samples, no model
    uv run python -m scripts.app_testing run NUMBER     # one agent run, 1 to 6
    uv run python -m scripts.app_testing table

Follows docs/research/2026-12-23-app-testing-protocol.md, which says where the two
versions of each application come from. They are expected in BASE/apps.
"""

import argparse
import json
import re
import shutil
import subprocess
import time
from pathlib import Path

from scripts.benchmark import agent_environment, api_error

REPOSITORY = Path(__file__).resolve().parents[1]
BASE = Path.home() / ".local/share/app-check"
RECORDS = REPOSITORY / "evidence/app-testing-records.jsonl"
MODEL = "claude-opus-5-6"
TIMEOUT, COST_LIMIT = 900, 2.0
ORDER = [
    ("mousepad", "fixed"),
    ("featherpad", "fixed"),
    ("featherpad", "broken"),
    ("mousepad", "broken"),
    ("idle", "broken"),
    ("idle", "fixed"),
]
EXPECTED = {"broken": "BROKEN", "fixed": "WORKS"}
PROGRAMS = {
    ("mousepad", "broken"): "mousepad-broken/bin/mousepad",
    ("mousepad", "fixed"): "mousepad-fixed/bin/mousepad",
    ("featherpad", "broken"): "featherpad-broken/bin/featherpad",
    ("featherpad", "fixed"): "featherpad-fixed/bin/featherpad",
    ("idle", "broken"): "py/cpython-3.14.6-linux-x86_64-gnu/bin/python3.14 -m idlelib",
    ("idle", "fixed"): "py/cpython-3.14.7-linux-x86_64-gnu/bin/python3.14 -m idlelib",
}
REQUESTS = {
    "mousepad": "Check whether the settings in Mousepad's Preferences window can be "
    "reached and changed with the keyboard alone.",
    "featherpad": "Check whether FeatherPad's Recently Modified menu shows file "
    "names correctly, using the files in {samples}.",
    "idle": "Check whether Replace All in IDLE's editor replaces every match above the "
    "cursor when the direction is Up and Wrap around is off, using "
    "{samples}/fruit.py.",
}
ENDING = (
    " Start it with {command} in a private desktop. Put WORKS or BROKEN on the first "
    "line of your answer, then say what you saw."
)
SAMPLES = {
    "mousepad": {},
    "featherpad": {"notes.txt": "Some notes\n", "R&D budget.txt": "Total: 1200\n"},
    "idle": {"fruit.py": "".join(f'basket_{n} = "apple"\n' for n in range(1, 9))},
}
SERVER = "agent-desktop"
# Nobody is there to answer these.
DISALLOWED = ["desktop_request_human", "desktop_request_host"]


def directory(number):
    return BASE / f"check-{number}"


def request(number):
    app, _ = ORDER[number - 1]
    place = directory(number)
    return (REQUESTS[app] + ENDING).format(
        samples=place / "samples", command=place / app
    )


def prepare():
    for number, (app, version) in enumerate(ORDER, 1):
        place = directory(number)
        shutil.rmtree(place, ignore_errors=True)
        (place / "samples").mkdir(parents=True)
        for name, text in SAMPLES[app].items():
            (place / "samples" / name).write_text(text)
        wrapper = place / app
        program, _, arguments = PROGRAMS[app, version].partition(" ")
        # The resolved path: the links are named "broken" and "fixed", and a session's
        # status can show the command line.
        program = (BASE / "apps" / program).resolve()
        wrapper.write_text(f'#!/bin/sh\nexec {program} {arguments} "$@"\n')
        wrapper.chmod(0o755)
        print(number, app, version, wrapper)


def verdict(text):
    """WORKS or BROKEN from the first line, or None when it has neither or both."""
    first = text.strip().splitlines()[0] if text.strip() else ""
    found = set(re.findall(r"\b(WORKS|BROKEN)\b", first))
    return found.pop() if len(found) == 1 else None


def read_transcript(path):
    events = []
    for line in path.read_text().splitlines():
        try:
            events.append(json.loads(line))
        except ValueError:
            pass
    calls = [
        block["name"].removeprefix(f"mcp__{SERVER}__")
        for event in events
        if event.get("type") == "assistant"
        for block in event["message"]["content"]
        if block.get("type") == "tool_use"
    ]
    init = next((e for e in events if e.get("subtype") == "init"), {})
    result = next((e for e in reversed(events) if e.get("type") == "result"), {})
    return {
        "model": init.get("model"),
        "client": init.get("claude_code_version"),
        "tools_offered": init.get("tools"),
        "tool_calls": len(calls),
        "calls": calls,
        "turns": result.get("num_turns"),
        "cost_usd": result.get("total_cost_usd"),
        "ended": result.get("subtype"),
        "api_error": api_error(result),
        "answer": result.get("result") or "",
    }


def run(number):
    app, version = ORDER[number - 1]
    logs = BASE / "logs"
    logs.mkdir(exist_ok=True)
    (BASE / "client").mkdir(exist_ok=True)
    transcript = logs / f"{number}-{int(time.time())}.jsonl"
    config = {
        "mcpServers": {
            SERVER: {
                "command": "uv",
                "args": ["--directory", str(REPOSITORY), "run", "agent-desktop-mcp"],
                "env": {"AGENT_DESKTOP_STATE_DIR": str(BASE / "state")},
            }
        }
    }
    argv = [
        *("claude", "-p", request(number), "--model", MODEL),
        *("--mcp-config", json.dumps(config), "--strict-mcp-config"),
        *("--setting-sources", "", "--tools", ""),
        *("--allowedTools", f"mcp__{SERVER}"),
        *("--disallowedTools", *(f"mcp__{SERVER}__{name}" for name in DISALLOWED)),
        *("--output-format", "stream-json", "--verbose", "--no-session-persistence"),
        *("--max-budget-usd", str(COST_LIMIT)),
    ]
    started = time.monotonic()
    with transcript.open("w") as out:
        try:
            done = subprocess.run(
                argv,
                cwd=BASE / "client",
                env={**agent_environment(), "DISABLE_AUTOUPDATER": "1"},
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=subprocess.PIPE,
                text=True,
                timeout=TIMEOUT,
            )
            code, stderr = done.returncode, done.stderr[-1000:]
        except subprocess.TimeoutExpired:
            code, stderr = None, f"timed out after {TIMEOUT} s"
    seen = read_transcript(transcript)
    given = verdict(seen["answer"])
    record = {
        "run": number,
        "app": app,
        "version": version,
        "expected": EXPECTED[version],
        "verdict": given,
        "right": given == EXPECTED[version],
        "seconds": round(time.monotonic() - started, 1),
        "exit_code": code,
        "stderr": stderr,
        "request": request(number),
        "transcript": transcript.name,
        **seen,
    }
    with RECORDS.open("a") as out:
        text = json.dumps(record, ensure_ascii=False)
        out.write(text.replace(str(Path.home()), "~") + "\n")
    print(json.dumps(record, indent=1, ensure_ascii=False))


def table():
    print("| Run | App | Version | Verdict | Right | Turns | Calls | Time | Cost |")
    print("| ---: | --- | --- | --- | --- | ---: | ---: | ---: | ---: |")
    for line in RECORDS.read_text().splitlines():
        r = json.loads(line)
        print(
            f"| {r['run']} | {r['app']} | {r['version']} | {r['verdict'] or 'none'} "
            f"| {'yes' if r['right'] else 'no'} | {r['turns']} | {r['tool_calls']} "
            f"| {r['seconds']:.0f} s | {r['cost_usd'] or 0:.2f} USD |"
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("prepare")
    commands.add_parser("run").add_argument(
        "number", type=int, choices=range(1, len(ORDER) + 1)
    )
    commands.add_parser("table")
    options = parser.parse_args()
    if options.command == "run":
        run(options.number)
    else:
        {"prepare": prepare, "table": table}[options.command]()


if __name__ == "__main__":
    main()
