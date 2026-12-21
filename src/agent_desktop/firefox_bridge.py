"""Opt in to a WebDriver BiDi port on the person's own Firefox, for host sessions.

Only the command-line flag --remote-debugging-port starts Firefox's remote
agent; no preference or environment variable does. While it runs:

- it listens on 127.0.0.1 only, without authentication. Web pages cannot
  connect (requests with an Origin header, or a Host other than a loopback
  address, are refused), but any local process can, of this user or another;
- every page sees navigator.webdriver true, whether or not a client is
  connected, and some sign-ins (Google) and bot checks refuse such a browser;
- unless remote.prefs.recommended is false, Firefox applies its automation
  preferences for the run: Safe Browsing, tracking protection, the popup
  blocker and updates are off. They are set on the default branch, so they
  never reach prefs.js and end with the run.

So the port is opened on demand (launch), not on every start, and only once
the profile turns the automation preferences off (setup). Nothing here quits
or restarts a running Firefox: the person does that.
"""

import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from . import core, printed
from .cookies import default_firefox_profile

PREF = "remote.prefs.recommended"
PREF_LINE = f'user_pref("{PREF}", false);'
SET_ANY = re.compile(r'user_pref\(\s*"remote\.prefs\.recommended"\s*,\s*(\w+)\s*\)')
HOME_MANAGER = (
    'programs.firefox.profiles.<name>.settings."remote.prefs.recommended" = false;'
)
LAUNCH_SECONDS = 20


def recommended_prefs_off(profile):
    """Whether the profile sets remote.prefs.recommended to false.

    user.js is read at every start and wins over prefs.js; the last line that
    sets it counts, as in Firefox.
    """
    value = None
    for name in ("prefs.js", "user.js"):
        try:
            text = (Path(profile) / name).read_text(errors="replace")
        except OSError:
            continue
        for found in SET_ANY.finditer(text):
            value = found.group(1)
    return value == "false"


def running_pid(profile):
    """The pid of the Firefox that holds the profile's lock, or None."""
    try:
        target = os.readlink(Path(profile) / "lock")
    except OSError:
        return None
    found = re.search(r":\+?(\d+)$", target)
    if not found:
        return None
    pid = int(found.group(1))
    try:
        name = Path(f"/proc/{pid}/comm").read_text().strip()
    except OSError:
        return None
    # firefox, firefox-bin or .firefox-wrapped, whatever the packaging.
    return pid if "firefox" in name.lower() else None


def bridge_port(profile):
    """The BiDi WebSocket the profile's Firefox is listening on, or None."""
    from .worker import listening_bridge

    return listening_bridge(Path(profile) / "WebDriverBiDiServer.json")


def profile_or_error(env=None):
    try:
        return default_firefox_profile(env)
    except core.DesktopError:
        raise core.DesktopError(
            "No default Firefox profile found (profiles.ini, with cookies). "
            "Set MOZ_APP_DATA to the folder that holds profiles.ini"
        ) from None


def status(env=None):
    """Where the person's default Firefox stands, and what to do next."""
    profile = profile_or_error(env)
    pid = running_pid(profile)
    port = bridge_port(profile) if pid else None
    prefs_off = recommended_prefs_off(profile)
    user_js = profile / "user.js"
    result = {
        "profile": str(profile),
        "running": pid is not None,
        "bidi": port is not None,
        "recommended_prefs_off": prefs_off,
        "user_js_managed": user_js.is_symlink(),
    }
    if not prefs_off and result["user_js_managed"]:
        result["next"] = f"user.js is managed elsewhere: set {HOME_MANAGER}"
    elif not prefs_off:
        result["next"] = "setup: " + printed.command("firefox-bridge", "setup")
    elif port:
        result["next"] = (
            "Ready: a host session's desktop_browser uses this Firefox. Quit it and "
            "start it as usual to close the port"
        )
    elif pid:
        result["next"] = (
            "Quit Firefox (its tabs come back on the next start if session restore "
            "is on), then: " + printed.command("firefox-bridge", "launch")
        )
    else:
        result["next"] = "launch: " + printed.command("firefox-bridge", "launch")
    return result


def setup(env=None):
    """Make the default profile keep Firefox's own settings under the bridge:
    append remote.prefs.recommended = false to its user.js."""
    profile = profile_or_error(env)
    user_js = profile / "user.js"
    if recommended_prefs_off(profile):
        return {"profile": str(profile), "changed": False, "already": PREF_LINE}
    if user_js.is_symlink() or (user_js.exists() and not os.access(user_js, os.W_OK)):
        raise core.DesktopError(
            f"{user_js} is managed elsewhere (a link or read-only, e.g. Home "
            f"Manager); nothing was written. Set it there: {HOME_MANAGER}"
        )
    existing = user_js.read_text(errors="replace") if user_js.exists() else ""
    separator = "" if not existing or existing.endswith("\n") else "\n"
    comment = (
        "// agent-desktop firefox-bridge setup: keep Safe Browsing, tracking "
        "protection,\n// the popup blocker and updates on while Firefox runs "
        "with a BiDi port.\n"
    )
    with open(user_js, "a", encoding="utf-8") as file:
        file.write(separator + comment + PREF_LINE + "\n")
    return {
        "profile": str(profile),
        "changed": True,
        "wrote": f"{user_js}: {PREF_LINE}",
        "note": "Takes effect at Firefox's next start",
    }


def launch(env=None, firefox=None):
    """Start the person's Firefox with a BiDi port on a random free port.

    Refused when it is already running (Firefox would only open a window in
    the running instance, without a port) and before setup.
    """
    env = os.environ if env is None else env
    profile = profile_or_error(env)
    pid = running_pid(profile)
    if pid:
        port = bridge_port(profile)
        if port:
            return {"profile": str(profile), "already": True, "bidi": True}
        raise core.DesktopError(
            "Firefox is running without a BiDi port, and only a new start can open "
            "one. Quit it (its tabs come back on the next start if session restore "
            "is on), then run this again. Nothing was started"
        )
    if not recommended_prefs_off(profile):
        raise core.DesktopError(
            "Under a BiDi port Firefox would turn off Safe Browsing, tracking "
            "protection, the popup blocker and updates for the run. First run "
            + printed.command("firefox-bridge", "setup")
            + f" (or set {HOME_MANAGER}). Nothing was started"
        )
    program = firefox or shutil.which("firefox", path=env.get("PATH"))
    if not program:
        raise core.DesktopError("No firefox on PATH")
    # Detached, so it outlives this command, as if started from a launcher.
    subprocess.Popen(
        [program, "--remote-debugging-port=0"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        env=dict(env),
    )
    deadline = time.monotonic() + LAUNCH_SECONDS
    while time.monotonic() < deadline:
        if bridge_port(profile):
            return {"profile": str(profile), "started": True, "bidi": True}
        time.sleep(0.25)
    raise core.DesktopError(
        f"Firefox did not open a BiDi port within {LAUNCH_SECONDS} s; check that "
        "it started with the default profile"
    )
