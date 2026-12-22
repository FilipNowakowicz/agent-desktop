"""The v0.1.1 evaluation: F2 workflows, repeated and with kills.

    uv run scripts/f2_evaluation.py check              # no model, no cost
    uv run scripts/f2_evaluation.py run                # resumable
    uv run scripts/f2_evaluation.py summary

`run` follows docs/research/2026-12-22-v011-evaluation-protocol.md: one agent
run at a time, in a fixed order, until the plan, the usage limit or the deadline
ends it. Every run leaves a "start" and an "end" line in the log, flushed
before the next begins, so a reboot loses at most the run in progress, which is
listed as aborted and done again.
"""

import argparse
import json
import os
import re
import statistics
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.f2_trials import (  # noqa: E402
    KEEP,
    TASKS,
    clopper_pearson,
    command,
    init_event,
    mcnemar,
)

VERSION = "v0.1.1"
MODEL = "claude-opus-5-6"
ORIGINAL = (22, 24, 25)  # The November protocol's seeds.
FRESH = tuple(range(31, 38))  # Consecutive, not selected.
LATE = {"f2-dataset-edit": "browser@e2", "f2-mixed-upload": "browser@e1"}
RECORDS = "evidence/v011-evaluation-records.jsonl"
USAGE = Path.home() / ".local/state/agent-usage/claude.json"
WEEK_LIMIT, WINDOW_LIMIT = 93, 85  # Percent: no run starts at or above these.
DEADLINE = datetime(2026, 12, 23, 13, 45).timestamp()  # Before the weekly reset.
ATTEMPTS = 3  # Per planned run, when the service ends it or the laptop stops.


def plan():
    runs = []

    def block(seed):
        for task, (options, cap, early) in TASKS.items():
            arms = [("baseline", None), ("early kill", early)]
            if task in LATE:
                arms.append(("late kill", LATE[task]))
            runs.extend((task, seed, arm, options, cap, inj) for arm, inj in arms)

    for seed in ORIGINAL:
        block(seed)
    runs.append(("f2-document-edit", 22, "worker kill", [], 1.0, "worker@2"))
    for seed in (22, 24):
        runs.append(("f2-mixed-upload", seed, "chromium", [], 1.5, None))
    for seed in FRESH:
        block(seed)
    return runs


def lines(path):
    path = Path(path)
    return (
        [json.loads(line) for line in path.read_text().splitlines()]
        if path.exists()
        else []
    )


def append(path, entry):
    with open(path, "a") as stream:
        stream.write(json.dumps(entry) + "\n")
        stream.flush()
        os.fsync(stream.fileno())


def key(entry):
    return entry["task"], entry["seed"], entry["arm"]


def usage(records):
    """(weekly %, five-hour %, when the window resets): the higher of the usage
    file and what the service told the latest run. A window that has reset
    since counts as 0."""
    seen = []
    try:
        seen.append(json.loads(USAGE.read_text())["rate_limits"])
    except (OSError, ValueError, KeyError):
        pass
    seen += [e["usage"] for e in records[-1:] if e.get("usage")]
    if not seen:
        raise SystemExit("No usage figures: not starting a run")
    now = time.time()

    def highest(name):
        live = [
            (s[name]["used_percentage"], s[name]["resets_at"])
            for s in seen
            if s.get(name) and s[name]["resets_at"] > now
        ]
        return max(live, default=(0, now))

    week, (window, reset) = highest("seven_day")[0], highest("five_hour")
    return week, window, reset


def reported_usage(run, task):
    """The last usage figures the service sent during a run."""
    last = None
    path = Path(run) / "agents" / task / "transcript.jsonl"
    try:
        text = path.read_text()
    except OSError:
        return None
    for line in text.splitlines():
        if '"rate_limit_event"' in line:
            try:
                windows = json.loads(line)["rate_limit_info"]["unifiedWindows"]
            except (ValueError, KeyError):
                continue
            last = {
                name: {
                    "used_percentage": round(100 * w["utilization"], 1),
                    "resets_at": w["resetsAt"],
                }
                for name, w in windows.items()
            }
    return last


def git(*arguments):
    return subprocess.run(
        ["git", *arguments], capture_output=True, text=True, check=True
    ).stdout.strip()


def provenance():
    """The commit, once the product under test is known to be the release."""
    if git("diff", "--name-only", VERSION, "--", "src", "pyproject.toml", "uv.lock"):
        raise SystemExit(f"src differs from {VERSION}: not the product under test")
    if git("status", "--porcelain", "--", "src", "scripts", "benchmarks"):
        raise SystemExit("Uncommitted harness changes: commit them first")
    return git("rev-parse", "HEAD")


def harness(argv):
    """(run directory, its record) for one harness invocation."""
    out = subprocess.run(argv, capture_output=True, text=True)
    found = re.search(r"artifacts/benchmark/[0-9a-f-]+", out.stdout)
    if not found:
        raise SystemExit(out.stdout[-2000:] + out.stderr[-2000:])
    data = json.loads((Path(found.group(0)) / "summary.json").read_text())
    return found.group(0), data["records"][0]


def check(args):
    """Without a model: every planned cell must fail its check, every kill must
    fire (at 0), and no process may be left."""
    bad = 0
    part, parts = map(int, args.part.split("/"))
    for task, seed, arm, options, cap, injection in plan()[part - 1 :: parts]:
        if injection:
            injection = re.sub(r"\d+$", "0", injection)
        run, record = harness(command(task, seed, options, cap, injection, True))
        fired = (record.get("injection") or {}).get("fired")
        fine = (
            not record.get("passed")
            and not record.get("error")
            and not record.get("leftover_processes")
            and (fired or not injection)
        )
        bad += not fine
        print("ok " if fine else "BAD", task, seed, arm, injection, run, flush=True)
    return bool(bad)


def wait_for_allowance(records):
    """True when a run may start; False when the evaluation is over."""
    while True:
        week, window, reset = usage(records)
        if week >= WEEK_LIMIT:
            print(f"STOP: weekly usage {week}%")
            return False
        if time.time() >= DEADLINE:
            print("STOP: deadline")
            return False
        if window < WINDOW_LIMIT:
            return True
        print(f"five-hour usage {window}%: waiting for its reset", flush=True)
        time.sleep(max(reset - time.time(), 0) + 60)


def run(args):
    commit = provenance()
    for task, seed, arm, options, cap, injection in plan():
        while True:
            records = lines(args.records)
            mine = [e for e in records if key(e) == (task, seed, arm)]
            ends = [e for e in mine if e["event"] == "end"]
            if any(e["verdict"] in ("pass", "fail") for e in ends):
                break
            if sum(e["event"] == "start" for e in mine) >= ATTEMPTS:
                print("GAVE UP", task, seed, arm, flush=True)
                break
            if not wait_for_allowance([e for e in records if e["event"] == "end"]):
                return 0
            head = {"task": task, "seed": seed, "arm": arm, "inject": injection}
            now = datetime.now().astimezone().isoformat(timespec="seconds")
            append(args.records, {"event": "start", **head, "at": now})
            argv = command(task, seed, options, cap, injection, False)
            directory, record = harness([*argv, "--model", MODEL])
            entry = {
                "event": "end",
                **head,
                "run": directory,
                "commit": commit,
                "cli": init_event({"run": directory, "task": task}).get(
                    "claude_code_version"
                ),
                "tools_offered": len(
                    init_event({"run": directory, "task": task}).get("tools") or []
                ),
                "verdict": record.get("verdict") or "fail",
                **{k: record[k] for k in KEEP if k in record},
            }
            entry["usage_tokens"] = record.get("usage")
            entry["usage"] = reported_usage(directory, task)
            append(args.records, entry)
            shown = ("verdict", "injection_outcome", "tool_calls", "elapsed_seconds")
            week = ((entry["usage"] or {}).get("seven_day") or {}).get(
                "used_percentage"
            )
            print(task, seed, arm, *(entry.get(k) for k in shown), week, flush=True)
            if record.get("api_error"):
                time.sleep(300)  # No tight retry loop on a refusal.
    print("PLAN COMPLETE")
    return 0


def spread(values):
    values = [v for v in values if v is not None]
    if not values:
        return None
    return {"median": statistics.median(values), "min": min(values), "max": max(values)}


def describe(runs):
    passed, total = sum(r["verdict"] == "pass" for r in runs), len(runs)
    return {
        "passed": f"{passed}/{total}",
        "ci95": clopper_pearson(passed, total),
        "tool_calls": spread([r.get("tool_calls") for r in runs]),
        "wall_s": spread([r.get("elapsed_seconds") for r in runs]),
        "tool_errors": sum(r.get("tool_errors") or 0 for r in runs),
        "cost_usd": round(sum(r.get("cost_usd") or 0 for r in runs), 2),
    }


def report(records):
    ends = [e for e in records if e["event"] == "end"]
    scored = [e for e in ends if e["verdict"] in ("pass", "fail")]
    unfired = [e for e in scored if e.get("injection_outcome") == "not fired"]
    counted = [e for e in scored if e not in unfired]
    arms = ("baseline", "early kill", "late kill")
    cells = {}
    for e in counted:
        cells.setdefault((e["task"], e["arm"]), []).append(e)
    out = {
        "models": sorted({str(e.get("model")) for e in ends}),
        "cli": sorted({str(e.get("cli")) for e in ends}),
        "runs_started": sum(e["event"] == "start" for e in records),
        "runs_ended": len(ends),
        "scored": len(scored),
        "not_scored": [f"{key(e)}: {e['verdict']}" for e in ends if e not in scored],
        "kill_not_fired": [f"{key(e)}: {e['verdict']}" for e in unfired],
        "cells": {f"{t} / {a}": describe(rs) for (t, a), rs in sorted(cells.items())},
        "arms": {},
        "outcomes": {},
        "pairs": {},
    }
    by_key = {key(e): e for e in counted}
    for arm in arms:
        for name, seeds in (
            ("all", ORIGINAL + FRESH),
            ("original seeds", ORIGINAL),
            ("fresh seeds", FRESH),
        ):
            rs = [e for e in counted if e["arm"] == arm and e["seed"] in seeds]
            if rs:
                out["arms"][f"{arm}, {name}"] = describe(rs)
        if arm == "baseline":
            continue
        rs = [e for e in counted if e["arm"] == arm]
        names = [e.get("injection_outcome") for e in rs]
        out["outcomes"][arm] = {n: names.count(n) for n in sorted(set(names))}
        pairs = [
            (by_key[(t, s, "baseline")]["verdict"], e["verdict"])
            for (t, s, a), e in by_key.items()
            if a == arm and (t, s, "baseline") in by_key
        ]
        b, c = pairs.count(("pass", "fail")), pairs.count(("fail", "pass"))
        out["pairs"][arm] = {
            "complete": len(pairs),
            "baseline_only_passed": b,
            "kill_only_passed": c,
            "mcnemar_p": mcnemar(b, c),
        }
    out["failures"] = [
        {k: e.get(k) for k in ("task", "seed", "arm", "run", "detail", "error")}
        for e in scored
        if e["verdict"] == "fail"
    ]
    out["leftovers"] = [
        key(e) for e in ends if e.get("leftover_processes") or e.get("cleanup_error")
    ]
    out["cost_usd"] = round(sum(e.get("cost_usd") or 0 for e in ends), 2)
    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("check", "run", "summary"))
    parser.add_argument("--records", default=RECORDS)
    parser.add_argument(
        "--part", default="1/1", help="check: K/N, one of N parts to run side by side"
    )
    args = parser.parse_args()
    if args.mode == "summary":
        print(json.dumps(report(lines(args.records)), indent=1))
        return 0
    return run(args) if args.mode == "run" else check(args)


if __name__ == "__main__":
    raise SystemExit(main())
