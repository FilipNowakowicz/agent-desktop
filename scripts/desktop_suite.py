"""Run the desktop test suite, one process per test module.

When Nix is installed, missing desktop tools come from runtime/nix (pinned) and
missing test applications from the current nixpkgs, as in the Checks workflow.
Applications already on PATH are kept.
Without the desktop tools it stops instead of passing with the desktop tests
skipped. Prints one line per module and writes each module's full output to
artifacts/suite/. Exits 1 if any module fails.

    uv run scripts/desktop_suite.py                       # every module
    uv run scripts/desktop_suite.py test_browser test_ui  # some modules
    uv run scripts/desktop_suite.py --jobs 5              # several at a time
"""

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOGS = ROOT / "artifacts" / "suite"
REQUIRED = ("labwc", "grim", "foot", "dbus-daemon")
RUNTIME = (*REQUIRED, "Xwayland", "wayvnc", "vncviewer", "wl-copy")
# Test applications: program on PATH -> nixpkgs attribute.
APPLICATIONS = {
    "firefox": "firefox",
    "chromium": "chromium",
    "libreoffice": "libreoffice",
    "mousepad": "mousepad",
    "zenity": "zenity",
    "xterm": "xterm",
    "wlr-randr": "wlr-randr",
    "xev": "xev",
    "xprop": "xprop",
    "xwininfo": "xwininfo",
}


def nix_build(runtime, attributes):
    """Build the runtime, if asked, and nixpkgs packages; return their bin folders."""
    with tempfile.TemporaryDirectory() as folder:
        # The flake reads ../patches. A checkout synced by on-worker has no .git, so
        # Nix would take runtime/nix alone; a copy of runtime/ works everywhere.
        shutil.copytree(ROOT / "runtime", Path(folder) / "runtime")
        flake = f"path:{folder}/runtime?dir=nix"
        packages = [flake] * runtime + [f"nixpkgs#{name}" for name in attributes]
        built = subprocess.run(
            ["nix", "build", "--no-link", "--print-out-paths", *packages],
            stdout=subprocess.PIPE,
            text=True,
        )
    if built.returncode:
        raise SystemExit("nix build of the missing tools failed")
    return [f"{path}/bin" for path in built.stdout.split()]


def desktop_path():
    """PATH with the missing desktop tools and test applications added."""
    entries = []
    if shutil.which("nix"):
        runtime = not all(map(shutil.which, RUNTIME))
        missing = [a for p, a in APPLICATIONS.items() if not shutil.which(p)]
        if runtime or missing:
            entries = nix_build(runtime, missing)
    path = os.pathsep.join([*entries, os.environ.get("PATH", os.defpath)])
    absent = [tool for tool in REQUIRED if not shutil.which(tool, path=path)]
    if absent:
        raise SystemExit(
            f"missing desktop tools: {', '.join(absent)}. Install them "
            "(runtime/INSTALL.md) or Nix; without them the desktop tests skip."
        )
    for program in APPLICATIONS:
        if not shutil.which(program, path=path):
            print(f"note: {program} is missing, so its tests skip", flush=True)
    return path


def modules(names):
    """Test files for names such as test_ui, tests.test_ui or tests/test_ui.py."""
    if not names:
        return sorted(path.name for path in (ROOT / "tests").glob("test*.py"))
    files = [re.split(r"[./]", name.removesuffix(".py"))[-1] + ".py" for name in names]
    unknown = [file for file in files if not (ROOT / "tests" / file).is_file()]
    if unknown:
        raise SystemExit(f"no such test module: {', '.join(unknown)}")
    return list(dict.fromkeys(files))


def run_module(file, env):
    """Run one test file; return whether it passed and its summary line."""
    # Discovery from the root makes both `scripts` and sibling test modules
    # importable, which `python -m unittest tests.NAME` does not.
    command = [sys.executable, "-m", "unittest", "discover", "-s", "tests"]
    started = time.monotonic()
    log = LOGS / f"{Path(file).stem}.log"
    with log.open("wb") as output:
        code = subprocess.run(
            [*command, "-p", file, "-v"],
            cwd=ROOT,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.STDOUT,
        ).returncode
    text = log.read_text(errors="replace")
    ran = re.findall(r"^Ran (\d+) tests? in", text, re.M)
    skipped = re.findall(r"^(?:OK|FAILED) \(.*?skipped=(\d+)", text, re.M)
    passed = code == 0 and bool(ran)
    line = (
        f"{'PASS' if passed else 'FAIL'} {Path(file).stem}: "
        f"{ran[-1] if ran else 'no'} tests, {skipped[-1] if skipped else 0} skipped, "
        f"{time.monotonic() - started:.0f} s"
    )
    if not passed:
        failures = re.findall(r"^(?:ERROR|FAIL): .*", text, re.M)
        details = [*failures, f"exit {code}, see {log.relative_to(ROOT)}"]
        line += "".join(f"\n    {detail}" for detail in details)
    return passed, line


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("modules", nargs="*", metavar="MODULE")
    parser.add_argument("-j", "--jobs", type=int, default=1)
    options = parser.parse_args()
    if options.jobs < 1:
        parser.error("--jobs must be at least 1")
    files = modules(options.modules)
    env = {**os.environ, "PATH": desktop_path()}
    LOGS.mkdir(parents=True, exist_ok=True)
    failed = 0
    with ThreadPoolExecutor(options.jobs) as pool:
        for future in as_completed([pool.submit(run_module, f, env) for f in files]):
            passed, line = future.result()
            failed += not passed
            print(line, flush=True)
    print(f"{len(files) - failed} of {len(files)} modules passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
