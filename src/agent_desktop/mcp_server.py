"""Stdio MCP adapter over the same session API used by the CLI."""

import functools
import json
import math
import os
import re
import time
import uuid

import anyio
from mcp.server.fastmcp import FastMCP, Image
from mcp.shared.session import RequestResponder
from mcp.types import TextContent

from . import core, printed, script_jobs

INSTRUCTIONS = """\
Private Linux desktops that do not touch the user's own screen. Create a session,
launch applications, take a screenshot, act using its observation token, verify
the result, and destroy the session when finished. Input tools and
desktop_actions accept screenshot=true to return the settled screen in the same
reply: prefer that to a separate screenshot call, and batch predictable steps in
desktop_actions.

Generated secrets (API keys, tokens, client secrets shown once): never read
them with "text" or screenshots; desktop_browser action "send" moves them to a
0600 file or a command's stdin and returns only a digest.

Logins, 2FA codes, CAPTCHAs and payment confirmations: never ask the user for
passwords or codes in chat and never type guessed credentials. When a task needs
a site the user is likely signed into in their own Firefox, first suggest they
copy that login into a profile (they run `agent-desktop import-cookies PROFILE
--site SITE`; then create the session with that profile), which keeps the work
in the background; or offer their own screen (desktop_request_host). Otherwise
call desktop_request_human with a short reason, tell the user that reason and the
returned take_command, then wait with desktop_control. For a login, pass
login=true and also give paste_command, which lets them paste a password from
their own clipboard, and suggest ticking "Remember me" (on some sites a
separate one for "sign in with" buttons) so the login survives the browser
closing. While the user has control,
your input and screenshots are refused. When control returns, take a new screenshot
before acting. To keep a login for later tasks, create sessions with the same
profile name (one session per profile at a time).

Each session has one controller at a time. This server holds a session's
controller lease while you use it (renewed by every call, released by default
after 60 seconds without calls). If another client controls a session, your input is
refused and nothing is sent; create your own session instead of sharing one.
A step whose delivery is uncertain is reported, never retried: check the
desktop before repeating it.

For web pages in a private session, desktop_browser drives Firefox through
its DOM (start, open, find, click, fill, select, text, wait): use it instead of
screenshots and coordinates where it applies. For other applications,
desktop_ui lists a window's controls through accessibility; where it shows the
control you need, act with a ui_action step in desktop_actions rather than by
coordinates. desktop_status without a session lists sessions; with logs=true
it shows why a session failed.

Only when the user asks you to act on their own screen (open an app there,
navigate, click) or accepts it for a login, call desktop_request_host with the reason. They confirm it;
then use the returned session with the same tools. Their windows are real: act
carefully, prefer reading before clicking, and never close their windows. If
input is refused because they are using the computer, wait a few seconds,
then take a new screenshot. If it is refused because the screen is locked or
off, stop and tell them. Their
screen rarely stops changing, so wait for a window title rather than
stable_ms (element waits need a private session). Call
desktop_destroy on that session as soon as you are done; it never closes their
applications. Use private sessions for everything else."""

EFFECTS_INSTRUCTIONS = """

Effects are on: every input, launch and desktop_actions reply (including
focus and ui_action steps) includes `effects`, what the action actually changed: `ui` (elements of
the focused window added, removed or changed, e.g. a field's new text, a
dialog's buttons, a status message; or the new window's first elements),
`files` written in the session home with a line diff, config changes as
`keys` ("[section] key: old → new"), application state under "app_state",
windows opened, closed or retitled, focus, and processes. Work from these
instead of looking: when the effects show what you needed, continue without a
screenshot, and take one only when the question is visual or the effects are
empty or surprising. Plan several steps in desktop_actions and give steps an
"expect" that names the effect: {"file": "~/out.txt", "contains": "Total"} or
{"file": "~/.config/App/settings.conf", "key": "section/key", "value": "4"}
(exact, no screenshot), or UI conditions such as {"element": "Saved"}; a
mismatch stops the run there. Applications often write after the reply: call
desktop_effects with the action's effect_id, and wait_for_file (e.g. "~/*.ods")
to wait for a save. "Nothing observed" is evidence only for its time window."""

# Experiment (E3, AGENT_DESKTOP_LOOK_DELTA=1): screenshot=true replies show
# only what changed since the last screenshot shown.
LOOK_DELTA = os.environ.get("AGENT_DESKTOP_LOOK_DELTA") == "1"
if LOOK_DELTA:
    INSTRUCTIONS += """

Screenshots after input show only what changed: with screenshot=true the reply
contains the changed part of the screen since your last screenshot (its
"region" is [x, y, width, height] on the desktop; the rest looks as before),
the whole screen when most of it changed (changed_only "whole frame"), or no
image with "unchanged": true (keep using your last image and its observation
token). Pass each image's own observation token, so x/y are in that image. Call desktop_screenshot when you need the whole
screen again."""

# Experiment baseline (AGENT_DESKTOP_LOOK=0): the server as it was before input
# could return a screenshot, for matched comparisons.
LOOK = os.environ.get("AGENT_DESKTOP_LOOK") != "0"
if not LOOK:
    INSTRUCTIONS = INSTRUCTIONS.replace(
        """verify
the result, and destroy the session when finished. Input tools and
desktop_actions accept screenshot=true to return the settled screen in the same
reply: prefer that to a separate screenshot call, and batch predictable steps in
desktop_actions.""",
        """verify
with another screenshot, and destroy the session when finished.""",
    )

if os.environ.get("AGENT_DESKTOP_EFFECTS") == "1":
    INSTRUCTIONS += EFFECTS_INSTRUCTIONS

ATLAS_INSTRUCTIONS = """

Effect atlas (experimental): desktop_atlas(query, app) finds which control of an
application changes a setting, where the control is, its default and the
configuration key it changes, learned and verified automatically. Use it before
searching menus and dialogs for a setting. desktop_set(session, app, control)
applies a verified setting directly, without the GUI; check that it took effect."""

if os.environ.get("AGENT_DESKTOP_ATLAS"):
    INSTRUCTIONS += ATLAS_INSTRUCTIONS

# D1 (experimental): the agent writes a program instead of single steps.
RUN = os.environ.get("AGENT_DESKTOP_RUN") == "1"
RUN_INSTRUCTIONS = """

Scripts (experimental): desktop_run executes Python against a session, so a
whole task (loops over rows, conditions, checks with assert) can be one call
instead of many. Look first (desktop_ui, a screenshot) to learn names, then
write the task as one script that ends with checks of the result."""

if RUN:
    INSTRUCTIONS += RUN_INSTRUCTIONS

# One controller id for this server's lifetime (AGENT_DESKTOP_CONTROLLER overrides).
CONTROLLER = os.environ.get("AGENT_DESKTOP_CONTROLLER") or (
    f"mcp-{os.getpid()}-{uuid.uuid4().hex[:8]}"
)


def call(session, operation, **arguments):
    """A session request made as this server's controller."""
    return core.request(session, operation, CONTROLLER, **arguments)


async def cancel_without_reply(self):
    """Cancel a request without answering it.

    MCP: the receiver of a cancellation should not respond to the request.
    mcp 1.x sends a "Request cancelled" error instead, and Claude Code closes
    the whole connection on that reply ("unknown message ID"). The handler
    then sees the cancellation and sends nothing either.
    """
    self._cancel_scope.cancel()
    # Completed, so the session drops it from its in-flight requests.
    self._completed = True


RequestResponder.cancel = cancel_without_reply

# Commands the person is asked to run must work in their terminal as printed.
INSTRUCTIONS = INSTRUCTIONS.replace(
    "`agent-desktop import-cookies", f"`{printed.prefix()} import-cookies"
)
mcp = FastMCP("Agent Desktop", instructions=INSTRUCTIONS)
# FastMCP takes no version, and clients would be told the MCP SDK's instead.
mcp._mcp_server.version = printed.version()

# PNG bytes of screenshot steps sent in one reply (the newest first if not all
# fit); the others are named by path only. The final screen is not counted.
STEP_IMAGE_BYTES = 4 * 1024 * 1024

# Each session's last whole-screen scale, for replies with no observation token.
SCALES = {}


def looked(session, result, screenshot, observation=None):
    """`result`, plus the settled screen when `screenshot` is true, at the scale
    of the screenshot the input was planned from, or else the session's last."""
    if not screenshot:
        return result
    scale = look_scale(session, observation)
    try:
        capture = call(
            session,
            "screenshot",
            **({"scale": scale} if scale != 1 else {}),
            settle_ms=core.SETTLE_MS,
            settle_timeout_ms=core.SETTLE_TIMEOUT_MS,
            **({"changed_only": True} if LOOK_DELTA else {}),
        )
        picture = (
            None
            if capture.get("unchanged")
            else Image(path=capture["path"]).to_image_content()
        )
    except Exception as error:
        return {
            **result,
            "observation_error": str(error),
            "recovery": "Observe the desktop before repeating the action; its result is preserved.",
        }
    if capture.get("unchanged"):
        # Nothing on screen differs from the last screenshot shown: no image.
        return {**result, "screenshot": capture}
    return [
        TextContent(type="text", text=json.dumps({**result, "screenshot": capture})),
        picture,
    ]


def look_scale(session, observation):
    """The scale of the screenshot input was planned from, else the session's last."""
    return observation_scale(observation) if observation else SCALES.get(session, 1)


def step_images(result):
    """The pictures of a sequence's screenshot steps, in step order.

    Notes in each entry of result["screenshots"] which image of the reply it is
    ("image", from 1), or why it has none ("image_omitted")."""
    entries = result.get("screenshots", [])
    images, left = {}, STEP_IMAGE_BYTES
    # Newest first: the latest screen matters most, and is always sent.
    for position in reversed(range(len(entries))):
        entry = entries[position]
        try:
            size = os.path.getsize(entry["path"])
            if images and size > left:
                entry["image_omitted"] = "the reply's image limit; open path to see it"
                left = 0
                continue
            images[position] = Image(path=entry["path"]).to_image_content()
            left -= size
        except OSError as error:
            entry["image_omitted"] = f"unreadable: {error}"
    ordered = sorted(images)
    for number, position in enumerate(ordered, 1):
        entries[position]["image"] = number
    return [images[position] for position in ordered]


def observation_scale(observation):
    """The scale of the screenshot an observation token came from (1 if none)."""
    try:
        scale = float(observation.partition("@")[2].split(",")[2])
    except (AttributeError, IndexError, ValueError):
        return 1
    return scale if 0.1 <= scale <= 1 else 1


def log_call(name, started, ok):
    """With AGENT_DESKTOP_CALL_LOG set (benchmarks), append the call's timing.

    The log measures time inside the tools, separate from the model's time.
    """
    path = os.environ.get("AGENT_DESKTOP_CALL_LOG")
    if not path:
        return
    record = {"tool": name, "start": started, "end": time.time(), "ok": ok}
    try:
        with open(path, "a") as stream:
            stream.write(json.dumps(record) + "\n")
    except OSError:
        pass


def tool(*, cancellable=False, **options):
    """Register a tool that runs in a worker thread.

    FastMCP runs synchronous tools on its event loop, so one long wait would
    block every other request of the server, including other sessions. A
    cancelled call stops waiting for its thread (the request it made to the
    session still finishes) and is not answered. Cancellable script jobs
    instead signal their job and wait for bounded process cleanup.
    """

    def register(function):
        @functools.wraps(function)
        async def threaded(*args, **kwargs):
            started = time.time()
            ok = False
            try:
                invoke = functools.partial(function, *args, **kwargs)
                if cancellable:
                    result = await script_jobs.cancellable_call(invoke)
                else:
                    result = await anyio.to_thread.run_sync(
                        invoke, abandon_on_cancel=True
                    )
                ok = True
                return result
            finally:
                log_call(function.__name__, started, ok)

        # Commands in a description must run as printed, as in INSTRUCTIONS.
        if threaded.__doc__:
            threaded.__doc__ = threaded.__doc__.replace(
                "`agent-desktop ", f"`{printed.prefix()} "
            )
        return mcp.tool(**options)(threaded)

    return register


@tool()
def desktop_create(
    mode: str = "headless",
    profile: str | None = None,
    guard_host: bool = False,
    renderer: str | None = None,
    render_device: str | None = None,
    size: str | None = None,
) -> dict:
    """Create a private Linux desktop. Visible mode opens a nested host Wayland window.

    A named profile keeps the session's home directory (browser logins, app
    settings) for later sessions; one session can use a profile at a time.
    Without a profile, everything is deleted at destroy; name one from the start
    when a site may need a login, or add one later with desktop_profiles
    (session, attach) before any application runs. guard_host blocks the
    system bus and common host-affecting commands (power, network, Bluetooth,
    brightness, pkill) for applications in the session; use it when testing
    panels, widgets or scripts that could change the real machine. renderer is
    pixman (software, the default), gles2 or vulkan. A compositor or shell under
    test may need gles2, with render_device such as /dev/dri/renderD128, but a
    GPU renderer starts only if the server was given the runtime's Mesa (see
    "GPU rendering" in USAGE.md); if create fails with EGL_EXT_platform_base or
    GBM, retry without renderer.
    size is WIDTHxHEIGHT for a headless desktop (default 1280x720); admin
    consoles and wide pages fit better at 1920x1080, at the cost of larger
    screenshots (scale them down).
    """
    return core.create(
        mode,
        profile=profile,
        guard_host=guard_host,
        renderer=renderer,
        render_device=render_device,
        size=size,
    )


@tool()
def desktop_profiles(
    session: str | None = None,
    attach: str | None = None,
    profile: str | None = None,
    note: str | None = None,
    cookies: str | None = None,
) -> list[dict] | dict:
    """List saved profiles and whether a session is using them.

    A profile may carry a note (shown as "note") saying what it is for, such as
    which account it signs in as. Read it before choosing an account in a site's
    chooser. If a site offers several accounts and no note says which, ask the
    person instead of guessing, then record the answer with profile and note
    (one line, up to 200 characters; an empty note clears it). Notes are not
    secrets: never put passwords or codes in them.

    With session and attach (a profile name), instead give that running private
    session the profile as its home, for a site that turns out to need a saved
    login. Applications started afterwards use it; the session must have no
    application running (close Firefox first, since it keeps the old home) and
    no profile yet, and the profile no other session (the refusal names it).

    With profile and cookies (a site such as example.com), instead list the
    cookies that profile holds for the site and its subdomains: host, name,
    path, expiry (or "session") and secure/http_only flags, plus its storage
    directories. Values are never shown. The profile must not be in use.
    """
    if cookies is not None:
        if (
            profile is None
            or note is not None
            or session is not None
            or attach is not None
        ):
            raise core.DesktopError(
                "Listing cookies takes profile and cookies (a site), "
                "and no note, session or attach"
            )
        from . import cookies as cookie_store

        return cookie_store.site_cookies(profile, [cookies])
    if profile is not None or note is not None:
        if profile is None or note is None or session is not None or attach is not None:
            raise core.DesktopError(
                "Setting a note takes profile and note (empty to clear), "
                "and no session or attach"
            )
        return core.set_profile_note(profile, note)
    if session is None and attach is None:
        return core.profiles()
    if session is None or attach is None:
        raise core.DesktopError("Attaching a profile needs both session and attach")
    return core.attach_profile(session, attach, CONTROLLER)


@tool()
def desktop_status(session: str | None = None, logs: bool = False) -> dict:
    """Get a session's health, profile, controller and application exit codes.

    Without session, list sessions with mode, status and controller, e.g. to
    find one left from earlier work: all that have not ended and the 10 newest
    that have. logs=true adds bounded compositor and application log tails;
    they are kept after a session stops or fails to start, so use it to see why.
    """
    if session is None:
        if logs:
            raise core.DesktopError("logs needs a session")
        return core.recent_sessions()
    if not logs:
        return call(session, "status")
    try:
        result = call(session, "status")
    except core.DesktopError as error:
        result = {"session": session, "status_error": str(error)}
    return {**result, "logs": core.logs(session)}


@tool()
def desktop_launch(session: str, argv: list[str], cwd: str | None = None) -> dict:
    """Launch an application argument list in the session's private environment.

    It runs in the session's private home unless cwd (an absolute directory)
    is given; use absolute paths for files.
    """
    return call(session, "launch", argv=argv, cwd=cwd)


@tool()
def desktop_windows(session: str) -> dict:
    """List desktop windows: id, title, app_id, states and parent. On a Hyprland
    host session each also has its workspace, when it can be told apart. To
    activate one, also on another workspace, run a desktop_actions step
    {"action": "focus", "window": ID}.
    exited_applications, if present, lists launched applications that have ended:
    failures (non-zero exit_code; -9 or 137: killed), and normal ends (0) of the
    last minute."""
    return call(session, "windows")


def desktop_atlas(query: str, app: str | None = None) -> list[dict]:
    """Find the control that changes a setting, e.g. query="highlight current
    line", app="mousepad": its location (menu or dialog tab and label), default
    state and the configuration key it changes. An empty query lists the app's
    known controls. Experimental: needs AGENT_DESKTOP_ATLAS."""
    from . import atlas

    return atlas.search(query, app)


def desktop_set(session: str, app: str, control: str) -> dict:
    """Apply a verified atlas setting without the GUI: write the configuration
    change learned for `control` (the control text from desktop_atlas) into the
    private session's home. Many applications pick the change up while running;
    others on their next start. Verify the result (e.g. desktop_ui). Not for
    host sessions. Experimental: needs AGENT_DESKTOP_ATLAS."""
    return call(
        session,
        "set",
        app=app,
        control=control,
        atlas=os.environ.get("AGENT_DESKTOP_ATLAS"),
    )


def desktop_effects(
    session: str,
    effect_id: int,
    wait_for_file: str | None = None,
    timeout: float = 10,
) -> dict:
    """Effects observed since an earlier action (by its effect_id), including
    files written after its reply. With wait_for_file (a "~/..." glob such as
    "~/*.ods"), first wait up to timeout seconds for a matching file to be
    written and go quiet; satisfied says whether it was. Experimental: only for
    sessions created with AGENT_DESKTOP_EFFECTS=1."""
    if wait_for_file is None:
        return call(session, "effects", effect_id=effect_id)
    return core.wait_effect(
        session, effect_id, wait_for_file, timeout=timeout, controller=CONTROLLER
    )


@tool()
def desktop_wait(
    session: str,
    title: str | None = None,
    app_id: str | None = None,
    gone: bool = False,
    stable_ms: int = 0,
    timeout: float = 10,
    element: str | None = None,
    role: str | None = None,
    text: str | None = None,
    seconds: float = 0,
    state: str | None = None,
    exact: bool = False,
    file: str | None = None,
    contains: str | None = None,
    key: str | None = None,
    value: str | None = None,
) -> dict:
    """Wait instead of polling with screenshots.

    With title (substring) and/or app_id (exact), wait for a matching window, or
    for none to remain if gone is true. With element (accessible name substring),
    role (exact, as listed by desktop_ui) and/or text (substring of its text or
    value), wait for a matching UI element, e.g. a "Saved" label, or for it to
    disappear when gone is true and no window is given. exact=true matches the
    whole name; state requires checked, unchecked, enabled, disabled, focused,
    selected, expanded, collapsed, editable, pressed, busy or idle. Elements
    are searched within the matched windows. With stable_ms, then wait
    until the screen has not changed for that long (a blinking caret is ignored).
    seconds (up to 30) pauses first, for changes no condition describes.
    file ("~/..." in the session home, or absolute) checks a result exactly:
    it exists, contains `contains`, and/or in an INI-style config has `key`
    ("section/key", e.g. "org/xfce/mousepad/preferences/view/tab-width") equal
    to `value`.
    Returns satisfied=false at the timeout (at most 120 s); when no window
    matched, open_windows lists the titles and app_ids that do exist, and
    exited_applications the launched applications that have ended (137: killed).
    When no element matched, hint says if element and text were mixed up.
    """
    return core.wait(
        session,
        title,
        app_id,
        gone,
        stable_ms,
        timeout,
        element,
        role,
        text,
        seconds,
        controller=CONTROLLER,
        state=state,
        exact=exact,
        file=file,
        contains=contains,
        key=key,
        value=value,
    )


@tool(structured_output=False)
def desktop_actions(
    session: str,
    actions: list[dict],
    observation: str | None = None,
    screenshot: bool = False,
    timeout: float | None = None,
) -> dict | list:
    """Run up to 50 steps in one call, e.g. click a field, type, press Return.

    Each step is {"action": NAME, ...arguments}. click, type and key take the
    arguments of desktop_click, desktop_type and desktop_key; wait takes those
    of desktop_wait (e.g. {"action": "wait", "seconds": 1}). The other steps
    exist only here: move {x, y} moves the pointer (hover); drag {x, y, to_x,
    to_y, button} presses, moves and releases; scroll {dy, dx, x, y} turns the
    wheel by notches (dy > 0 down, dx > 0 right, at x/y or the pointer); focus
    {window} activates a window id from desktop_windows and waits for it;
    ui_action acts on a desktop_ui element, naming its UI action as "name", e.g.
    {"action": "ui_action", "node": "n5", "name": "set_text", "text": "Ada"}.
    key_down and key_up take "key" (a keysym or
    logo/ctrl/alt/shift) to hold a key across steps; everything held is released
    when the run ends, however it ends, and after the screenshot=true image, so
    that image can show what a held key displays.
    Pass the observation token of the screenshot you planned from; coordinates
    in every step are then in that screenshot's image. Input is sent only while
    windows and focus are as they were after the previous step; otherwise the
    run stops and reports which step and why. No other client can send input
    while the steps run. Steps are never retried: a step reported with
    "uncertain": true may or may not have happened, so check before repeating it.

    Guarded steps: plan several steps ahead and say what each should cause.
    Any step can carry "expect": desktop_wait conditions (title, app_id, gone,
    element, role, text, state, exact, file, contains, key, value, timeout
    default 5) that must hold after
    it, e.g. {"action": "key", "key": "Return", "expect": {"title": "Saved"}};
    if not, the run stops there with "expectation": true and the step counted
    as done. A ui_action step can name its target instead of a node id
    (element, role, state, exact, window, app), looked up when the step
    runs: {"action": "ui_action", "element": "Save", "role": "push button",
    "name": "press"}; it must match exactly one element, otherwise nothing is
    sent and the run stops. timeout (seconds) bounds the whole run.

    With screenshot=true the reply ends with the screen after the last step run
    (also when the run stopped early), once it has been still for 0.3 s (at most
    3 s; "settled" says which).

    To also see the screen on the way, e.g. a dialog before it closes, put up to 4
    {"action": "screenshot"} steps (optional region and scale, as in
    desktop_screenshot) between the others. Their images come in step order,
    before the final one, and are kept when a later step stops the run;
    "screenshots" lists each with its step. Plan further input from the last
    screen only: earlier ones have no observation token, and coordinates of later
    steps stay in the screenshot you passed. A screenshot step does not accept a
    new window; put a wait step for its title before it. With a region, only that
    part has to be still: on a screen that never stops changing, end with such a
    step instead of screenshot=true, which then takes the full 3 s.
    """
    try:
        scale = look_scale(session, observation)
        result = core.run_actions(
            session,
            actions,
            observation,
            CONTROLLER,
            timeout,
            release_held=not screenshot,
            look={
                **({"scale": scale} if scale != 1 else {}),
                **({"track": True} if LOOK_DELTA else {}),
            },
        )
        images = step_images(result)
        reply = looked(session, result, screenshot, observation)
        if not images:
            return reply
        if isinstance(reply, dict):
            return [TextContent(type="text", text=json.dumps(reply)), *images]
        return [reply[0], *images, *reply[1:]]
    finally:
        if screenshot:
            core.release_held_keys(session, actions, CONTROLLER)


@tool()
def desktop_browser(
    session: str,
    action: str,
    url: str | None = None,
    selector: str | None = None,
    text: str | None = None,
    exact: bool = False,
    value: str | None = None,
    tab: int | None = None,
    new_tab: bool = False,
    gone: bool = False,
    timeout: float | None = None,
    within: str | None = None,
    frame: str | None = None,
    steps: list[dict] | None = None,
    seconds: float | None = None,
    context: str | None = None,
    source: str | None = None,
    site: str | None = None,
    to_file: str | None = None,
    to_command: list[str] | None = None,
    reveal: int | None = None,
    overwrite: bool = False,
    dialog: str | None = None,
) -> dict:
    """Use Firefox in a private session through its DOM, without screenshots.

    action "start" opens Firefox (url optional) with a local WebDriver BiDi
    bridge, or connects to one already started in the session with
    --remote-debugging-port (other actions connect to that one too); a Firefox
    started without it must be closed first. Then: "open" a url
    (new_tab for a new tab; it returns once the page has loaded and its
    requests and DOM have been still for 0.5 s, at most timeout, default 10;
    settled says which), "close" (the current tab), "tabs", "text" (visible text of the page or
    selector), "find" (elements by CSS selector or by visible text, label or
    placeholder, or a selector's matches that hold the text; exact for the whole text; each item has its text, label, value
    and a unique selector), "wait" (until found, or gone, with the same items; up to
    60 s; with neither, until the page stops loading and changing, e.g. after
    a click that loads a page you have not seen yet; seconds pauses first, up
    to 30, and alone is a plain pause), "click", "fill" (replace a field's text with value, typed as real
    keys) and "select" (an option of a <select> by text or value). click, fill
    and select need exactly one visible, enabled match, otherwise nothing is
    done and the matches are listed. If a modal or overlay is on top of the
    match, click and fill fail with covered: naming it (role, label, start of
    its text) and send nothing; deal with it first. find, wait, text, click,
    fill, select, save and send also search the page's shown iframes (chat
    widgets, payment and login forms; other origins too): an item from a
    frame has frame (e.g. "f1") and frame_url, and its selector is unique in
    that frame. Matches in two frames are ambiguous; pass frame="f1" (or
    "top") to search only that one. within stays inside one frame.
    Replies include the page url and title,
    and the element's value afterwards (never a password's). A click on a
    checkbox, radio or switch, or on its label, also returns toggle (before,
    after, changed): changed false means it was delivered and did nothing.
    A page's alert, confirm or prompt is dismissed and listed in dialogs;
    dialog="accept" accepts it (value answers a prompt that a click opens).
    tab picks a tab by
    index from "tabs"; context picks its stable context id instead (not both).
    Later calls stay on that context even if tabs reorder. If it closes, actions
    fail with target_lost; list tabs and explicitly select again. within narrows a target to the
    row, list item, form or dialog containing that text, e.g. text="Edit",
    within="mallory". action "steps" runs a list of these actions in one call
    (steps=[{"action": "fill", "selector": "#u", "value": "admin"},
    {"action": "click", "text": "Sign in"}, {"action": "wait", "text":
    "Dashboard"}]) and stops at the first failure or unmet wait: plan several
    actions per call. Faster and more exact than pixels for web pages; use
    screenshots for visual questions. Don't pause a fixed number of seconds:
    after "open" read the page directly; after a click use {"action": "wait"},
    or wait for a text you expect.
    load_failed means Firefox shows its error page, not the site; it says why.
    A bot-check page ("Just a moment...", "Performing security verification")
    makes open, text, find and wait reply challenge: true with a hint: wait a
    few seconds, else hand off with desktop_request_human; never try to solve it.
    A text wait also matches the page title.

    For secrets (a generated API key, token or password shown once), never use
    "text", and don't find it first: give "send" its selector directly (e.g.
    selector="[role=dialog] code"). find and wait replace text that looks like
    a credential with "<hidden: looks like a secret, N chars; use send>" and
    list the field in hidden, but not every secret looks like one. "send" moves one element's text, or with source="clipboard"
    the session clipboard (e.g. after clicking a Copy button), to to_file (a new
    0600 file; relative paths are in the session home, which in a session
    with a profile is the profile's and stays after destroy, so prefer an
    absolute path in your own scratch folder; overwrite to replace) or
    to a command's stdin (to_command=["gh", "secret", "set", "NAME"]; its output
    is discarded). The reply has only its bytes, sha256 and a prefix of reveal
    characters (default 4, 0 for none), and only bytes for a value under 16 bytes. Ambiguous matches are refused unlisted.
    When a shell tool (curl, yt-dlp) needs the browser's login, use
    source="cookies" with site="example.com": it writes the live cookies for
    that site as a Netscape cookies.txt and returns only their count. The file
    may stay for a long job, outside the repository or in a gitignored path;
    delete it when the job ends. Never copy or edit a profile's cookie files by
    hand: to see which cookies a profile holds for a site, call desktop_profiles
    with profile and cookies (values are never shown); to remove a site's login
    from a profile no session is using, run
    `agent-desktop forget-site PROFILE --site SITE`.

    For data too large or too long to read here (an API listing, a long
    table), action "save" writes the page's text, or one element's
    (selector/text; for JSON click "Raw Data" and save "pre"), to to_file and
    returns bytes and sha256 only, up to 8 MiB (to_file as for send). Then read
    the file locally.

    action "download" fetches url with the browser's login and waits until the
    file is complete (timeout, default 120 s, up to 600). It returns the file's
    path in the session's ~/Downloads (or to_file, moved there as 0600; in a
    profile session ~/Downloads is kept, so move the file out), name,
    bytes and sha256: don't poll the folder or repeat it. A PDF the browser
    shows in its viewer is saved as the original file (content_type and
    from_viewer in the receipt); without url, download saves the PDF the tab
    shows (a form result or blob too). Don't page through a PDF to read it:
    download it and read the file locally. If the url opens another page
    instead (a login), it says so and saves nothing.

    On a host session it uses the person's own Firefox, if they started it with
    --remote-debugging-port, e.g. by `agent-desktop firefox-bridge launch`
    ("start" only connects): read any tab, but open
    your own with new_tab (it opens in the background) and act only there, or
    in a tab they name. This does not move their pointer or keyboard. Without
    a BiDi port, "open" with new_tab still opens an http(s) url as a new tab
    of their running Firefox, but that tab cannot be read or driven, and its
    window may stay in the background.
    """
    arguments = {
        "url": url,
        "selector": selector,
        "text": text,
        "exact": exact,
        "value": value,
        "tab": tab,
        "context": context,
        "new_tab": new_tab,
        "gone": gone,
        "timeout": timeout,
        "within": within,
        "frame": frame,
        "steps": steps,
        "seconds": seconds,
        "source": source,
        "site": site,
        "to_file": to_file,
        "to_command": to_command,
        "reveal": reveal,
        "overwrite": overwrite or None,
        "dialog": dialog,
    }
    return call(
        session,
        "browser",
        action=action,
        **{k: v for k, v in arguments.items() if v is not None},
    )


@tool()
def desktop_ui(
    session: str,
    app: str | None = None,
    window: str | None = None,
    max_nodes: int = 300,
) -> str:
    """List visible UI elements through accessibility, one indented line each:
    id, role, name, states, text, value and actions.

    Use it for native applications (dialogs, settings, forms, office apps)
    before clicking by coordinates: act on an element with a desktop_actions
    ui_action step, by id ({"action": "ui_action", "node": "n5", "name":
    "press"}) or by name ({"action": "ui_action", "element": "Save", "role":
    "push button", "name": "press"}); names are "press", "focus", "set_text"
    (with "text"), "select" or a listed action. Filter by application name
    and/or window title substring. Usually much smaller than a screenshot and
    exact about labels and field contents. Some applications expose little
    (e.g. Chromium needs --force-renderer-accessibility); for web pages in
    Firefox use desktop_browser instead.
    """
    return core.render_tree(
        call(session, "ui", app=app, window=window, max_nodes=max_nodes)
    )


@tool(structured_output=False)
def desktop_screenshot(
    session: str, region: list[int] | None = None, scale: float | None = None
) -> list:
    """Return a private desktop PNG plus dimensions, artifact path and observation.

    Pass the observation token to input tools to refuse input if windows, focus
    or the output changed since this screenshot. To save image tokens, region
    [x, y, width, height] captures part of the desktop and scale (0.1-1) shrinks
    the image; with a region, scale up to 2 enlarges small text. Input tools given this screenshot's observation interpret x/y as
    coordinates in this image; without an observation they are desktop pixels.
    """
    capture = call(
        session,
        "screenshot",
        region=region,
        scale=scale,
        **({"track": True} if LOOK_DELTA and region is None else {}),
    )
    if region is None:
        SCALES[session] = scale or 1
    return [
        TextContent(type="text", text=json.dumps(capture)),
        Image(path=capture["path"]),
    ]


@tool(structured_output=False)
def desktop_type(
    session: str,
    text: str,
    observation: str | None = None,
    screenshot: bool = False,
) -> dict | list:
    """Type up to 10000 characters into the private focused app, about 8 ms per key.

    Verify the result afterward. Paste long text instead of typing it.

    With screenshot=true the reply also contains the screen once it has been still
    for 0.3 s (at most 3 s; "settled" says which), with its observation token,
    so no separate desktop_screenshot call is needed. Still means repainted, not
    necessarily finished: check that the result is what you expected.
    """
    return looked(
        session,
        call(session, "type", text=text, observation=observation),
        screenshot,
        observation,
    )


@tool(structured_output=False)
def desktop_key(
    session: str,
    key: str,
    modifiers: list[str] | None = None,
    repeat: int = 1,
    observation: str | None = None,
    screenshot: bool = False,
) -> dict | list:
    """Send a keysym such as Return or Right, optionally with ctrl/alt/shift/logo
    modifiers (super, meta, win and cmd also mean logo; or as a chord: "ctrl+t",
    "ctrl+shift+Tab") and repeated up to 100 times. delivered means sent to the
    compositor, not handled by the app. To hold a key across other input, use
    key_down and key_up steps in desktop_actions.

    With screenshot=true the reply also contains the screen once it has been still
    for 0.3 s (at most 3 s; "settled" says which), with its observation token,
    so no separate desktop_screenshot call is needed. Still means repainted, not
    necessarily finished: check that the result is what you expected.
    """
    result = call(
        session,
        "key",
        key=key,
        modifiers=modifiers or [],
        repeat=repeat,
        observation=observation,
    )
    return looked(session, result, screenshot, observation)


@tool(structured_output=False)
def desktop_click(
    session: str,
    x: int,
    y: int,
    button: str = "left",
    count: int = 1,
    observation: str | None = None,
    screenshot: bool = False,
) -> dict | list:
    """Click at x/y: coordinates in the screenshot whose observation is passed,
    otherwise desktop pixels. Fails outside the desktop. count=2 is a double click,
    e.g. to open a list row or select a word.

    With screenshot=true the reply also contains the screen once it has been still
    for 0.3 s (at most 3 s; "settled" says which), with its observation token,
    so no separate desktop_screenshot call is needed. Still means repainted, not
    necessarily finished: check that the result is what you expected.
    """
    result = call(
        session,
        "click",
        x=x,
        y=y,
        button=button,
        count=count,
        observation=observation,
    )
    return looked(session, result, screenshot, observation)


@tool()
def desktop_request_human(
    session: str,
    reason: str | None = None,
    withdraw: bool = False,
    login: bool = False,
) -> dict:
    """Ask the user to take control, e.g. to log in, enter a 2FA code or pass a CAPTCHA.

    Do not ask the user for passwords or codes. For a login to a site they likely
    use in their own Firefox, first suggest importing it (agent-desktop
    import-cookies PROFILE --site SITE) instead. After this call, end your turn
    with a message giving the reason and the returned take_command
    (paste_command for a login): the user doesn't see tool results, and a long
    wait may run in the background with nothing shown. Wait with desktop_control
    only after that message. While they have
    control, input and screenshots are refused; afterwards take a new screenshot.
    withdraw=true cancels a pending request (e.g. the user chose another way),
    keeping the session; a takeover already under way lasts until they release it.
    login=true, for a sign-in in the bridged Firefox: when they take control it
    is reopened without the remote agent, which sites such as Google refuse,
    and started under the bridge again when they release it (control's
    last.browser says whether that worked). Find the tab again with "tabs".
    """
    if withdraw:
        return call(session, "request_human", withdraw=True)
    result = call(session, "request_human", reason=reason, login=login or None)
    if isinstance(result, dict) and result.get("request"):
        result["next"] = (
            "Tell the user the reason and the take_command"
            + (" (or paste_command)" if login else "")
            + " in a message now and end your turn; they don't see this reply. "
            "Wait with desktop_control after they answer."
        )
    return result


@tool()
def desktop_request_host(reason: str, minutes: float = 15) -> dict:
    """Ask the user to let you act on their own screen.

    Only for tasks the user asked to happen on their screen. They see the reason
    and approve or decline. Waits up to 50 seconds; if it returns status
    "pending", tell the user to click the notification (or, if "detail" says none
    was shown, to run the command it gives) and call again with the same reason. On approval this returns a host session to use with the other
    tools until it expires (minutes, at most 240) or you destroy it.
    Applications you launch there stay open afterwards. Your input pauses while
    the user is typing or moving the mouse. "browser" says whether
    desktop_browser can use their own Firefox (it needs a WebDriver BiDi port;
    without one, its detail says how they can opt in, and you never restart
    their Firefox yourself), "prefs" is a warning to pass on, and "keys" warns when an extension there (such as Tridactyl) takes key presses
    outside text fields as commands.
    If your client asked the user before this call, the session starts at once.
    The approval is for you alone. While another agent has the screen, the user is
    asked whether to end its session for yours; yours can end the same way.
    If the call is refused before it runs (a client permission prompt that was
    declined or that no one could answer), nothing was started: tell the user,
    and call again only when they say so.
    """
    return core.request_host(
        reason, minutes, client_approved=core.client_approves_host()
    )


@tool()
def desktop_control(session: str, wait_seconds: int = 0) -> dict:
    """Report who controls the session, any pending request for the user and
    which client holds the controller lease.

    With wait_seconds (up to 600), wait until the user has finished and control
    is back with the agent; call again if it is still pending. Before a wait
    for a desktop_request_human request, the user must already have its
    take_command from your message: they don't see tool results.
    """
    return core.wait_for_agent_control(session, wait_seconds, CONTROLLER)


@tool()
def desktop_destroy(session: str) -> dict:
    """Stop a session's owned processes and remove its private runtime/configuration."""
    info = core.manifest(session)
    if (
        info.get("mode") == "host"
        and info.get("status") in ("starting", "ready")
        and not core.owns_host(session)
    ):
        raise core.DesktopError(
            "The person approved this host session for another client; it was left "
            "running. They can end it with "
            f"`{printed.command('host', 'stop')}`."
        )
    return core.destroy(session)


def desktop_run(
    session: str, code: str, timeout: float = 60, screenshot: bool = False
) -> dict | list:
    """Run a Python script against a private session: many steps in one call,
    with loops, conditions and assert checks.

    The script starts with `from agent_desktop.script import *`, giving:
    find(element, role, text, state, exact, window, app, within) -> nodes
    (dicts: id, role, name, states, text, value, actions), where
    within="mallory" keeps the row, list item, dialog or form containing that
    text; one(...) -> the single match; text(...); rows() -> visible table rows
    as lists of cell texts; press(...); set_text(element, value, ...); select(...);
    act(node, action, text); type_text(s); key("ctrl+s"); click(x, y);
    scroll(dy); focus(window id or title); windows(); wait(timeout=10,
    title=, app_id=, element=, role=, text=, state=, gone=, stable_ms=,
    file=, contains=, key=, value=) raising TimeoutError; browser(action,
    ...) as desktop_browser; home() (the session home as a Path);
    screenshot() -> path; launch(argv, cwd=None) starts a session-owned app
    that outlives the script. element matches a name substring; lookups raise
    LookupError unless exactly one element matches. Any exception stops the
    script; earlier steps stay done. Use print for what you want back.

    Returns exit_code, stdout and stderr (the last 8000 characters each) and
    seconds; timeout (at most 300 s) and cancellation stop and reap the ordinary
    script process group. cleanup reports the result; detached descendants are
    not guaranteed. Launch persistent apps through the session worker. operations
    reports helper calls that returned and any call with unknown delivery; a
    worker call already in flight may still finish. With screenshot=true the
    reply also contains the settled screen.
    """
    info = core.manifest(session)
    if info.get("mode") == "host":
        raise core.DesktopError(
            "desktop_run is not available on the host session: the person is "
            "at this screen. Use single steps there."
        )
    timeout = float(timeout)
    if not math.isfinite(timeout):
        raise core.DesktopError("Script timeout must be finite")
    timeout = min(max(timeout, 1), 300)
    environment = {
        **os.environ,
        "AGENT_DESKTOP_SESSION": session,
        "AGENT_DESKTOP_CONTROLLER": CONTROLLER,
    }
    result = script_jobs.run(code, environment, timeout)
    cancelled = script_jobs.CANCELLATION.get()
    if cancelled is not None and cancelled.is_set():
        return result
    return looked(session, result, screenshot)


if RUN:
    tool(structured_output=False, cancellable=True)(desktop_run)

# Experimental tools are offered only with the variable they need, so they cost
# no schema otherwise (tool-surface review, 2026-11-26).
if os.environ.get("AGENT_DESKTOP_ATLAS"):
    tool()(desktop_atlas)
    tool()(desktop_set)
if os.environ.get("AGENT_DESKTOP_EFFECTS") == "1":
    tool()(desktop_effects)


# Experiment baseline (AGENT_DESKTOP_GUARDS=0): sequences without the
# guarded-step description, for matched comparisons.
if os.environ.get("AGENT_DESKTOP_GUARDS") == "0":
    for registered in mcp._tool_manager.list_tools():
        if registered.name == "desktop_actions":
            registered.description = re.sub(
                r"\n\s*\n\s*Guarded steps:.*?(?=\n\s*\n)",
                "",
                registered.description,
                flags=re.S,
            )

if not LOOK:
    for registered in mcp._tool_manager.list_tools():
        if registered.parameters.get("properties", {}).pop("screenshot", None):
            registered.description = re.split(
                r"\n\s*\n\s*With screenshot=true", registered.description
            )[0]


def main():
    core.use_runtime()
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
