"""Preflight checks for the private desktop runtime.

Each check reports ok, warn or fail with a hint. `smoke` additionally creates a
session, captures it and destroys it. Nothing here changes the host.
"""

import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from . import browser, core, printed
from .worker import find_registryd

# Stock wlroots versions with the reproduced Xwayland mapping race.
AFFECTED_WLROOTS = ("0.19.3", "0.20.2")
REPAIR_MARKER = "agent-desktop-xwayland-repair"


def run(argv, timeout=5):
    try:
        result = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as error:
        return None, str(error)
    return result.returncode, (result.stdout + result.stderr).strip()


def tool(name, required, hint):
    variable = "AGENT_DESKTOP_" + name.upper().replace("-", "_")
    executable = shutil.which(os.environ.get(variable, name))
    if executable:
        return {"check": name, "status": "ok", "path": executable}
    return {
        "check": name,
        "status": "fail" if required else "warn",
        "detail": "not found on PATH" + (f" or in {variable}" if required else ""),
        "hint": hint,
    }


SONAME_WLROOTS = {"10": "0.15", "11": "0.16", "12": "0.17"}


def wlroots(labwc):
    """Which wlroots this labwc loads, and whether it is the project's repair."""
    _, output = run([labwc, "--version"])
    version = re.search(r"wlroots-([0-9.]+)", output or "")
    version = version.group(1) if version else None
    _, libraries = run(["ldd", labwc])
    library = re.search(r"libwlroots[^\s]* => (\S+)", libraries or "")
    library = Path(library.group(1)).resolve() if library else None
    if version is None and library:
        # Older labwc releases omit wlroots from --version; use the library name.
        named = re.search(r"libwlroots-([0-9]+\.[0-9]+)", library.name)
        version = named.group(1) if named else None
        # Before 0.18 the library was libwlroots.so.<soname> (Ubuntu 24.04: 12).
        numbered = re.search(r"libwlroots\.so\.([0-9]+)", library.name)
        if version is None and numbered:
            version = SONAME_WLROOTS.get(numbered.group(1))
    repaired = bool(library and (library.parent / REPAIR_MARKER).exists())
    result = {"check": "wlroots", "version": version, "library": str(library)}
    if repaired:
        marker = (library.parent / REPAIR_MARKER).read_text().strip()
        return {**result, "status": "ok", "detail": f"repaired runtime ({marker})"}
    if version and any(v.startswith(version + ".") for v in AFFECTED_WLROOTS):
        return {
            **result,
            "status": "warn",
            "detail": f"wlroots {version}.x: the patch level is unknown, and "
            f"{', '.join(AFFECTED_WLROOTS)} can leave X11 windows unmapped",
            "hint": "native Wayland apps are unaffected; for X11 apps build the "
            "repair (scripts/build_xwayland_runtime.sh, runtime/README.md)",
        }
    if version in AFFECTED_WLROOTS:
        return {
            **result,
            "status": "warn",
            "detail": f"stock wlroots {version} can leave X11 windows unmapped",
            "hint": "native Wayland apps are unaffected; for X11 apps build the "
            "repair (scripts/build_xwayland_runtime.sh, runtime/README.md)",
        }
    if version:
        return {**result, "status": "ok"}
    return {
        **result,
        "status": "warn",
        "detail": "could not determine the wlroots version labwc uses",
    }


def firefox():
    """The Firefox desktop_browser would start. Everything else works without."""
    executable = shutil.which("firefox")
    if not executable:
        return {
            "check": "firefox",
            "status": "warn",
            "detail": "not found on PATH; desktop_browser is unavailable",
            "hint": f"see {browser.FIREFOX_GUIDE}",
        }
    if browser.snap_launcher(executable):
        return {
            "check": "firefox",
            "status": "warn",
            "path": executable,
            "detail": "starts the Firefox snap, which does not work in a private "
            "session; desktop_browser is unavailable",
            "hint": f"install Mozilla's package: {browser.FIREFOX_GUIDE}",
        }
    return {"check": "firefox", "status": "ok", "path": executable}


def runtime_directory():
    try:
        host = str(core.host_runtime_dir())
    except core.DesktopError as error:
        return {"check": "XDG_RUNTIME_DIR", "status": "fail", "detail": str(error)}
    if not Path(host).is_dir() or not os.access(host, os.W_OK):
        return {
            "check": "XDG_RUNTIME_DIR",
            "status": "fail",
            "detail": f"not writable: {host!r}",
            "hint": "run from a normal login session or export a private 0700 directory",
        }
    # The longest socket a session creates must fit in sockaddr_un (108 bytes).
    longest = Path(host) / "agent-desktop" / ("0" * 12) / "takeover-control.sock"
    if len(str(longest).encode()) >= 108:
        return {
            "check": "XDG_RUNTIME_DIR",
            "status": "fail",
            "detail": f"path too long for session sockets: {host}",
        }
    result = {"check": "XDG_RUNTIME_DIR", "status": "ok", "path": host}
    if not os.environ.get("XDG_RUNTIME_DIR"):
        result["detail"] = "unset; using a private directory under /tmp"
    return result


def accessibility():
    registryd = find_registryd()
    if registryd:
        return {"check": "at-spi2-registryd", "status": "ok", "path": registryd}
    return {
        "check": "at-spi2-registryd",
        "status": "warn",
        "detail": "not found; semantic UI tools are unavailable",
        "hint": "install at-spi2-core or set AGENT_DESKTOP_AT_SPI_REGISTRYD",
    }


def smoke():
    started = time.monotonic()
    try:
        session = core.create()["session"]
    except core.DesktopError as error:
        return {"check": "smoke", "status": "fail", "detail": str(error)[:500]}
    try:
        capture = core.request(session, "screenshot")
        detail = f"{capture['width']}x{capture['height']} capture"
    except core.DesktopError as error:
        detail = None
        failure = str(error)[:500]
    finally:
        cleanup = core.destroy(session)
    elapsed = round(time.monotonic() - started, 2)
    if detail is None:
        return {"check": "smoke", "status": "fail", "detail": failure}
    if cleanup.get("status") != "stopped":
        return {"check": "smoke", "status": "fail", "detail": f"cleanup: {cleanup}"}
    return {"check": "smoke", "status": "ok", "detail": f"{detail} in {elapsed} s"}


def runtime_selection():
    prefix = core.runtime_prefix()
    if prefix is None:
        return {"check": "runtime", "status": "ok", "detail": "tools from PATH"}
    if not (prefix / "bin").is_dir():
        return {
            "check": "runtime",
            "status": "fail",
            "detail": f"selected runtime has no bin directory: {prefix}",
            "hint": "fix AGENT_DESKTOP_RUNTIME or rebuild the runtime (runtime/INSTALL.md)",
        }
    return {"check": "runtime", "status": "ok", "path": str(prefix)}


def renderer():
    """The configured compositor renderer, and the render nodes to choose from."""
    nodes = core.render_nodes()
    listed = ", ".join(f"{n} ({d or 'unknown driver'})" for n, d in nodes.items())
    try:
        chosen = core.compositor_renderer()
    except core.DesktopError as error:
        return {
            "check": "renderer",
            "status": "fail",
            "detail": str(error),
            "render_nodes": nodes,
        }
    result = {
        "check": "renderer",
        "status": "ok",
        "detail": chosen["name"],
        "render_nodes": nodes,
    }
    if chosen["device"]:
        result["detail"] += f" on {chosen['device']}"
    elif chosen["name"] != "pixman" and len(nodes) != 1:
        result["status"] = "warn"
        result["hint"] = (
            "set AGENT_DESKTOP_RENDER_DEVICE to one of: " + listed
            if nodes
            else "no accessible render node; use pixman"
        )
    return result


RUNTIME_TOOLS = {
    "labwc": "the private compositor",
    "grim": "screenshots",
    "dbus-daemon": "the session's private bus",
}
RUNTIME_HINT = (
    "The desktop runtime is missing or incomplete. Install it with Nix, or with "
    f"install-ubuntu.sh on Ubuntu 24.04: {core.INSTALL_GUIDE}"
)


def doctor(with_smoke=False):
    core.use_runtime()
    checks = [
        runtime_selection(),
        *(
            tool(name, True, f"part of the desktop runtime ({purpose})")
            for name, purpose in RUNTIME_TOOLS.items()
        ),
        tool(
            "Xwayland",
            False,
            "install Xwayland for X11 applications; some versions of labwc "
            "(0.9 on Fedora 44) do not start without it",
        ),
        tool("wayvnc", False, "install wayvnc for `view` and `take`"),
        tool("vncviewer", False, "install TigerVNC's vncviewer for `view` and `take`"),
        firefox(),
        runtime_directory(),
        accessibility(),
        renderer(),
    ]
    labwc = checks[1].get("path")
    if labwc:
        checks.append(wlroots(labwc))
    if with_smoke and all(c["status"] != "fail" for c in checks):
        checks.append(smoke())
    statuses = {c["status"] for c in checks}
    overall = "fail" if "fail" in statuses else "warn" if "warn" in statuses else "ok"
    result = {"status": overall, "version": printed.version()}
    if any(c["check"] in RUNTIME_TOOLS and c["status"] == "fail" for c in checks):
        result["hint"] = RUNTIME_HINT
    return {**result, "checks": checks}
