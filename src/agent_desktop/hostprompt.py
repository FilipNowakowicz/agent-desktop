"""Show a host-session request as a notification and record the answer.

Runs detached from the requesting client, so a tool call never has to block
for the whole time the person takes to decide.
"""

import html
import json
import subprocess
import sys
import time
from pathlib import Path

from . import printed
from .core import write_host_request


def body(request):
    """The notification's text. The reason is the agent's, so it is shown as one
    quoted line after ours: notify-send expands backslash escapes, notification
    servers read markup, and a line break could imitate the line that says what
    a click does."""
    reason = "".join(c if c.isprintable() else " " for c in request["reason"])
    reason = html.escape(" ".join(reason.split()), quote=False).replace("\\", "\\\\")
    ends = ""
    if request.get("ends_session"):
        until = request.get("ends_session_until")
        until = time.strftime(" until %H:%M", time.localtime(until)) if until else ""
        ends = (
            f"Your screen is already in use by another session{until}. "
            "Allowing ends that session; declining leaves it running.\n"
        )
    return (
        f"{ends}{request['minutes']:g} min. Click to allow; dismiss to decline. "
        f"Terminal: {printed.command('host', 'approve')}\n"
        f"The agent's reason: \u201c{reason}\u201d"
    )


def title(request):
    if request.get("ends_session"):
        return "Allow a different agent to use your screen?"
    return "Allow an agent to use your screen?"


def main():
    path = Path(sys.argv[1])
    request = json.loads(path.read_text())
    remaining = max(1, int(request["expires"] - time.time()))
    try:
        chosen = subprocess.run(
            [
                "notify-send",
                "--app-name=Agent Desktop",
                "--urgency=critical",
                f"--expire-time={remaining * 1000}",
                "--action=default=Allow",
                "--action=deny=Decline",
                # Nothing after this is an option, whatever the text starts with.
                "--",
                title(request),
                body(request),
            ],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=remaining + 5,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return
    try:
        current = json.loads(path.read_text())
    except (OSError, ValueError):
        return
    # A terminal answer, or a newer request, takes precedence.
    if current.get("id") != request["id"] or current.get("answer"):
        return
    current["answer"] = "approved" if chosen == "default" else "declined"
    write_host_request(path, current)


if __name__ == "__main__":
    main()
