# Desktop user guide

Session control, observation, human handoff and runtime limits. Every operation
targets an explicit session identifier. For a first session, start with the
[quick start](../README.md#quick-start).

## Use a persistent desktop

Complete the [installation steps](../README.md#installation). The commands in this guide
start with `uv run`, for a checkout of the repository (after
`uv sync --managed-python --locked`). If you installed the package with
`uv tool install`, leave `uv run` out:

```sh
uv run agent-desktop create
# Optional alternative: create --mode visible opens a host window.
# Commands return JSON. Use the returned session identifier:
uv run agent-desktop launch SESSION -- foot --config=/dev/null
uv run agent-desktop windows SESSION
uv run agent-desktop focus SESSION WINDOW_ID
uv run agent-desktop screenshot SESSION
uv run agent-desktop type SESSION 'hello café λ'
uv run agent-desktop key SESSION Return
uv run agent-desktop click SESSION 640 360
uv run agent-desktop drag SESSION 300 400 900 400
uv run agent-desktop scroll SESSION 120
uv run agent-desktop status SESSION
uv run agent-desktop logs SESSION
uv run agent-desktop destroy SESSION
uv run agent-desktop list
```

Typing is paced at about 8 ms per key (`AGENT_DESKTOP_KEY_INTERVAL_MS`), so
1,000 characters take about 8 s. In private sessions each switch between `type`
and `key` within a second, and each switch between characters and Tab/Return
inside a `type` text, first waits up to 1 s for the screen to stop changing. Without
this, LibreOffice applied Home, Down and Tab after text sent later, and text
sent right after a shortcut reached the cell instead of the Name Box. Host sessions skip the wait. Paste long text instead
of typing it.

Headless mode never opens a host window. Visible mode requires a Wayland host and
opens a nested desktop window that you can inspect and interact with directly.
Opening that window can change host focus; closing it ends the nested session.
While the nested window has host focus, your physical keyboard input also reaches
the agent's desktop, so do not type into it unintentionally. Use the read-only `view`
observer below to watch a headless session without this.

To observe a headless session without forwarding human input, install optional
`wayvnc` and TigerVNC's `vncviewer`, then run:

```sh
uv run agent-desktop view SESSION
```

The observer uses a Unix VNC socket inside the private session runtime directory,
with input disabled on the server and clipboard transfer/remote resizing disabled
in the client. It opens no TCP listener. Closing the viewer preserves the desktop.
TigerVNC's graphical client needs a host X11 display or Xwayland; the applications
inside the private desktop remain native Wayland. Without `DISPLAY` (SSH, a
container), `view` and `take` refuse before starting anything. Override optional tools with
`--wayvnc`, `--viewer`, `AGENT_DESKTOP_WAYVNC` or `AGENT_DESKTOP_VIEWER`.

`windows` (MCP: `desktop_windows`) also has `exited_applications` when launched
applications have ended: `pid`, `command` (the program's name, without arguments),
`exit_code` (negative for a signal: -9 is killed; a wrapper script reports 137) and
`seconds_ago`. A failure stays listed for the rest of the session, since it explains a
missing window however late you look. A normal end (exit code 0) is listed for one minute:
it can be a launcher that handed over to another process, or an application that closed
at once. At most 10 are listed, newest first. Firefox restarts made by the session for a
person's login are left out; `status` lists every application.

`desktop_status` without `session` lists every session that has not ended and the 10
newest that have. `older_ended_sessions` counts the rest, whose records stay until
`prune`. `agent-desktop list` shows them all.

## MCP tools

The MCP server offers 17 tools by default: `desktop_create`, `desktop_destroy`,
`desktop_status`, `desktop_profiles`, `desktop_launch`, `desktop_windows`,
`desktop_screenshot`, `desktop_click`, `desktop_type`, `desktop_key`,
`desktop_actions`, `desktop_wait`, `desktop_ui`, `desktop_browser`,
`desktop_request_human`, `desktop_control` and `desktop_request_host`. The CLI
keeps every command listed in this guide.

**Changed on 2026-11-26 (breaking for MCP clients).** Twelve tools that agents
had not chosen in daily use were removed from the default list
([review](research/2026-11-26-tool-surface-review.md)). Use instead:

| Removed tool | Use instead |
| --- | --- |
| `desktop_list` | `desktop_status` without `session` |
| `desktop_logs` | `desktop_status(session, logs=true)`, also for a stopped or failed session |
| `desktop_move`, `desktop_drag`, `desktop_scroll`, `desktop_focus` | `move`, `drag`, `scroll` and `focus` steps in `desktop_actions` (same arguments) |
| `desktop_ui_action` | a `ui_action` step in `desktop_actions`, by node id or by name |
| `desktop_check` | `desktop_wait` (file, config key, element state) or a step's `expect`; the CLI's `check` keeps the full predicates |
| `desktop_operation` | the CLI's `operation` command |
| `desktop_atlas`, `desktop_set` | offered only when the server has `AGENT_DESKTOP_ATLAS` |
| `desktop_effects` | offered only when the server has `AGENT_DESKTOP_EFFECTS=1` |

`desktop_run` remains opt-in with `AGENT_DESKTOP_RUN=1`.

## Waiting

`agent-desktop wait SESSION --title Settings --stable-ms 500 --timeout 10` (MCP:
`desktop_wait`) waits for a window whose title contains the text (or `--app-id`,
or `--gone` for its disappearance), then until the screen has not changed for
`--stable-ms`, ignoring changes of at most 400 px² such as a blinking caret. It
returns `satisfied: false` at the timeout instead of failing; when no window
matched, `open_windows` lists the titles and app ids that do exist, and
`exited_applications` the pid and exit code of launched applications that have
ended (137 means killed). A launcher that hands over to another process and ends
is listed too.
With accessibility, `--element NAME`, `--role ROLE` and `--text TEXT` wait for a
matching UI element (e.g. a "Saved" label or a field containing a value), or for
its disappearance with `--gone`, so an action's outcome can be verified without a
screenshot. `--element` searches names and `--text` searches text and values: a
LibreOffice paragraph, for example, has text but no name. If the timeout passes with no
match and a visible element has the words in the other place, `hint` names the argument
to use (for a step's `expect`, `stopped.hint`). It does not quote the element, does not
change what matches, and is left out when both arguments were given. `--file ~/out.txt --contains Total` waits for a result file in the
session home (or an absolute path), and `--file ~/.config/App/app.conf --key
section/key --value 4` for a setting in an INI-style file (GSettings keyfiles,
`.conf`, `.ini`; GVariant type prefixes and quotes are ignored). These read the
files directly and work as step expectations too.
File waits and file step expectations accept only regular files, read at most
2 MiB and require valid UTF-8. A nonregular, oversized, unreadable or changing
file cannot satisfy the condition; the timeout result explains the unavailable
evidence. A successful read describes that interval, not future stability.

## Semantic UI (accessibility)

When `at-spi2-core` is installed, each session runs its own AT-SPI registry on its
private bus and enables accessibility for its applications only (overriding host
settings such as `NO_AT_BRIDGE` or `GTK_A11Y=none` inside the session). The
registry is found in the usual libexec locations or through
`AGENT_DESKTOP_AT_SPI_REGISTRYD`; `status` reports `accessibility`.

`uv run agent-desktop ui SESSION [--app NAME] [--window TITLE]` (MCP: `desktop_ui`) lists
visible elements as a flat list with depth: role, name, states, text, value and
actions; unnamed layout containers are omitted. `ui-action SESSION NODE press|focus|set_text --text ...` (MCP: a `ui_action` step in
`desktop_actions`) acts without coordinates, which Wayland does not provide to
AT-SPI. Coverage depends on the toolkit: GTK 3/4 expose rich trees; Chromium needs
`--force-renderer-accessibility` (sessions set `ACCESSIBILITY_ENABLED=1`) and gets
`set_text` by focusing the field and typing, and `select` on radio buttons and
list options through their own `check` or `select` action (an already checked
one reports `already` and sends nothing; other elements report an error and
receive no input); Firefox needs `GNOME_ACCESSIBILITY=1`,
which sessions set; Qt 6 (kdialog) works;
X11-only and custom-drawn applications may expose little. Like other input, actions are refused while a person has control.

Listings report truncation (including its limiting reason) and unreadable
subtrees. A read stops after 3 s (`time limit`). Windows are read in order, so on
a slow machine, or with an application of many elements, a dialog that opened
last can be on screen and missing from the listing: filter by `app`, or use a
screenshot. A name-based action in `desktop_actions`, or a script's `one`,
`press`, `set_text` or `select`, refuses an incomplete listing even if only one
match was returned. Narrow by `app` or `window` and read again. A script's
`find` and `rows` remain list-compatible and expose source-read metadata in
`.coverage`; filtering with `within` preserves those limits. A returned element
can establish presence, but partial results cannot establish uniqueness or
absence. Even a complete listing covers only visible accessibility content,
not offscreen, virtualized or persisted application data.

An action reported as delivered is only what the application said it accepted;
verify the effect. Observed exceptions: in a GTK 3 menu bar (Thunar), `click`
on any menu opened the first menu, so open menus with a pointer click or the
keyboard; Chromium accepted `press` on a settings radio button without changing
it; Chromium exposes only the part of a page it has rendered, so scroll before
waiting for an element further down.

Chromium's "Open File" dialog comes from the desktop portal when the session can
start one (`xdg-desktop-portal` with a file chooser backend such as
`xdg-desktop-portal-gtk`), and Return accepts a typed path. Without a portal
Chromium shows its own GTK dialog, where Return usually does nothing: type the
path, then click **Open** with the pointer. In both cases check that the page
names the chosen file.

## Scoped state checks (experimental)

`agent-desktop check SESSION 'JSON'` and script
`check(predicate)` (MCP clients: `desktop_wait` or a step's `expect` cover the
file, config and element cases) read one condition and return a structured result. Compare
`status` explicitly: `satisfied`, `violated`, or `unknown`. An unknown result is
not a passing check. Each result retains the predicate, session, observation
interval, scope and bounded evidence. These checks do not send input or prove
which action caused an observed state.

```json
{"kind":"file","path":"~/result.txt","text":"done\n"}
{"kind":"config","path":"~/app.ini","key":"view/wrap","value":"true"}
{"kind":"ui","query":{"element":"Name","exact":true},"claim":"value","field":"text","equals":"Ada"}
{"kind":"ui","query":{"role":"check box","window":"Settings"},"claim":"all","state":"checked"}
{"kind":"browser_context","context":"ID from browser tabs","url":"https://example.com/"}
```

File checks support exact `text`, substring `contains`, `sha256` or boolean
`exists` (default true), combined as a conjunction. They read regular files up
to 2 MiB and detect replacement or changes during a content read. `~/` means the
session's home, including named profiles; absolute paths are explicit. Config
checks support strict INI section/key values, with duplicate/unsupported syntax
reported as unknown. File evidence contains size, timestamp and digest, not the
actual contents. File/config checks require a private session.

UI `query` accepts element, role, text, state, exact, app and window. Claims are
`exists`, `absent`, `unique`, `value` and `all`. `value` needs `equals` and a field
(`value`, `text` or `name`). `all` needs a separate expected `state`, and its
query must not already filter by state. It requires a nonempty domain. Visible
witnesses can establish presence; visible counterexamples can refute absence,
uniqueness or all-state checks even when coverage is partial. Missing, malformed,
truncated or unreadable coverage cannot establish absence, uniqueness or
universal success. Node IDs in evidence are witnesses, not a guarantee against
subsequent UI changes. Complete UI scope still excludes offscreen/virtualized
records and persisted application data.

Browser checks enumerate current contexts without selecting another one. A
context ID identifies a tab, not a document revision. Optional URL equality is
exact. Observation failures, missing element fields, unsupported encodings and
human control return unknown. Invalid predicates raise an input error. Reads
are not atomic across the session; inspect current state before acting.

## Desktop size

Headless desktops are 1280×720 unless created with a size: `agent-desktop create
--size 1920x1080` or `desktop_create(size="1920x1080")`, between 640×480 and
3840×2400. Admin consoles and wide tables fit better at 1920×1080, where a 1280×720
Firefox viewport left a page's action menu out of reach. Firefox opens maximised in
a sized desktop. Larger desktops make larger screenshots, so scale them down.
`status` reports the size. Visible and host sessions take the size of their window
or screen.

## Partial and scaled screenshots

`screenshot --region X,Y,W,H --scale 0.5` (MCP: `desktop_screenshot(region=...,
scale=...)`) captures part of the desktop and/or shrinks it (0.1–1) to save image
tokens. With a region, `scale` up to 2 enlarges it, for small text or icons; the
whole screen is never enlarged. The result reports `region` and `scale`. Coordinates follow the token you
pass: with this screenshot's `observation`, input tools (and every step of an
action sequence) take x/y in this image and convert them; without a token, x/y
are desktop pixels. Do not convert manually and also pass the token, or the
scaling is applied twice. The token's layout part always describes the whole
desktop: the session, output, windows, focus and window states. It does not
change with content inside a window, such as a browser's new tab or page, nor
with popups and layer-shell panels; in browsers it guards window-level changes
only.

## Act and see in one call

Input tools and `desktop_actions` accept `screenshot=true` (CLI: `--screenshot`):
after the input, the reply also carries a screenshot taken once the screen has
been still for 0.3 s (blinking carets ignored), at most 3 s later, with its
observation token. When the input carried an `observation` from a scaled
screenshot, this one is taken at the same scale. `settled` says which happened
(`quiet` or `changing`) and `settle_ms` how long it took. A still screen means the application stopped
repainting, not that it finished: a slow reply can arrive later, and a failed
input leaves the screen still too, so check the image. On their own,
`screenshot --settle-ms MS` (worker request `settle_ms`, `settle_timeout_ms`)
waits the same way before capturing. This saves a model round trip after most
inputs; `AGENT_DESKTOP_LOOK=0` hides the option (an experiment baseline).
If an optional MCP capture or image read fails after input, the original action
result is returned with `observation_error`; observe before repeating the action.
Optional effect collection failures similarly return `effects_error` alongside
the action result. Neither error means that the input was undone.
`AGENT_DESKTOP_LOOK_DELTA=1` (experimental, MCP) returns only the changed part
of the screen since the last screenshot shown, the whole screen above 40%
change, or no image with `unchanged: true`; it did not reduce input tokens
enough to be the default ([report](research/2026-10-11-observation-discipline.md)).

## Web pages through the DOM (browser bridge)

`desktop_browser` (CLI: `agent-desktop browser SESSION ACTION ...`) drives Firefox
in a private session through WebDriver BiDi instead of pixels. `start` launches
Firefox (with the session's pinned profile) and `--remote-debugging-port=0`,
which listens on a free localhost port; Firefox must not already run in that
session. Then:

| Action | Does |
| --- | --- |
| `open` | navigate to `url`, wait for the load, then until the page settles (below); `new_tab` for a new tab |
| `tabs` | list tabs with stable `context` IDs, url and title; `tab` or `context` picks one for later calls |
| `close` | close the current tab |
| `text` | visible text of the page or of `selector` (up to 8000 characters) |
| `find` | elements by CSS `selector`, or by visible `text`, label or placeholder (`exact` for the whole text); each item has its tag, attributes, classes, text, label, value and a `selector` that matches only that element at the moment; text that looks like a credential is hidden (see below) |
| `wait` | until an element is found, or `gone` (up to 60 s), with the same items as `find`; with neither `selector` nor `text`, until the page settles; `seconds` (up to 30) pauses first, and alone is a plain pause, as in action sequences |
| `click`, `fill`, `select` | act on the one visible, enabled match; `fill` replaces a field's text with `value` as typed keys; `select` picks an option by text or value |
| `send` | move a secret to `to_file` or a command's stdin (`to_command`) without returning it; see below |
| `download` | fetch `url` with the browser's login and wait for the file, or save the PDF the tab shows (no `url`); see below |
| `save` | write the page's text, or one element's, to `to_file` (up to 8 MiB) and return only its size and digest |

A page's `alert()`, `confirm()` or `prompt()` is dismissed, as Cancel or Escape would, and
the reply lists it in `dialogs` with its `type`, `text` and whether it was `accepted`; after
an error the message names it. A delivered click on "Delete" with a dismissed `confirm` has
therefore deleted nothing. Read the text, then repeat the action with `dialog: "accept"`
(CLI `--dialog accept`); with `click`, `value` answers a `prompt`. It counts for that action
only, and not for a dialog that was already open before it, except with `wait` and the
other actions that send no input. "Leave this page?" (`beforeunload`) is always accepted, since the action asked
to leave, and listed. A dialog that opens between two actions stays open until the next one,
so it can also be answered by coordinates. `start` always dismisses; for a dialog that was open
before Firefox was connected, as one of the page it starts with can be, `type` and `text` say
`unknown`. Load such a page with `open` to read or accept it. On your own Firefox only dialogs in the agent's tabs, or
in one it is acting in, are answered.

A page has **settled** when it has finished loading and, for 0.5 s, has started or
finished no request and has none open (followed through BiDi network events for
its tab; a request open longer than 5 s, such as a long poll, is ignored) and its
DOM has not changed (a `MutationObserver` in a sandbox the page cannot see). Single-page
apps such as cloud consoles finish `load` first and then fetch and render their
content, so before this `open` could return while the page still said "Loading",
and agents paused 5 to 12 seconds after it. `open` (and `start` with a `url`) waits
for this up to `timeout` seconds (default 10, 0 to skip) and reports `settled` and
`settle_ms`; `settled: false` means the page was still changing (a clock, a
ticker), not an error. `{"action": "wait"}` with no target waits the same way, up to
`timeout`, and is unmet if the page never settles: use it after a click that loads
a page you haven't seen yet, when there is no text to wait for. A plain `seconds`
pause right after `open` or `click` in `steps` carries a one-line `hint`.

**Pages that do not load.** When Firefox shows its own error page (unknown host, refused
connection, bad certificate), `open` fails with "The page did not load" and Firefox's
reason. `start`, `text`, `find` and `wait` reply `load_failed` with that reason. A `wait`
is then unmet, also with `gone`, and does not run to its timeout; `steps` stops there. An
error status with a page of its own, such as a 404, counts as loaded.

**Bot-check pages.** A page that looks like a bot-check interstitial (Cloudflare's
"Just a moment..." and similar) makes `open`, `text`, `find` and `wait` reply
`challenge: true` with a `challenge_hint`: wait a few seconds (a bare `wait`) for
it to clear, and if it persists hand off with `desktop_request_human` (the person
solves it) or use their own Firefox via `desktop_request_host`. The tool never
tries to solve or bypass it. Detection is conservative (`browser.challenge_reason`):
the title starts with "Just a moment", or the page has one of the elements
`#challenge-form`, `#challenge-running`, `#challenge-stage`, `#cf-challenge-running`,
or its whole visible text is at most 800 characters and holds "Performing security
verification", "Checking your browser before", "Verify you are human" or
"Verifying you are human". A long page that merely says "just a moment", or a form
with a Turnstile widget, is not flagged; a challenge with other wording is missed.
A text `wait` (not one with a `selector`) also matches the document title, which
`find` does not search: the reply says `title_matches: true`, and with `gone` the
wait is unmet while the title still holds the text.

`within` narrows a target to the row, list item, form or dialog containing a
text (`text="Edit", within="mallory"`). `steps` runs a list of these actions in
one call and stops at the first failure or unmet wait. Any action connects to a
Firefox already started in the session with `--remote-debugging-port`.
Clicks and keys are trusted input events from Firefox itself. If several
elements match, or the match is disabled, nothing happens and the matches are
listed. If something else is on top of the match where the click would land
(a modal or overlay), `click` and `fill` are refused with `covered:` and the
covering element, and nothing is sent. The cover is named by its tag, id or
classes, role and label, with the first 40 characters of its text. When what is
hit lies inside a dialog (`dialog`, `role=dialog` or `alertdialog`,
`aria-modal`), the dialog is named; when it is a backdrop, an open dialog
elsewhere on the page is named after it, for example
`covered: the element is under div.backdrop; a dialog is open: div[role=dialog]
("Security check") "Remind me later"`. If something opens over the match just as
the click is sent, the click is stopped before the page receives it and refused
the same way (the pointer has moved). A cover that opens at that moment in an
enclosing document, over a frame, is not seen.

**Frames.** `find`, `wait`, `text`, `click`, `fill`, `select`, `save` and `send`
also search the tab's iframes, same-origin and cross-origin alike (support chat
widgets, payment and login forms). A frame whose element is hidden (`display:
none`, zero size) is skipped with its own frames, and at most 20 documents are
searched per tab (`frames_not_searched` counts the rest). An item from a frame
has `frame`, a short name such as `f1` that stays the frame's while it exists,
and `frame_url` without its query or fragment. Its `selector` is unique within
that frame. The same match in two frames is ambiguous: nothing is sent, and the
error lists both frames. Pass `frame` (`"f1"`, or `"top"` for the page itself;
CLI `--frame`) to search only one. `within` stays inside one frame. `text` with
a selector returns the first match, in the page and then in the frames in
order, and names its frame. `text` without one adds each frame's text under
`frames` after the page's own. A click or fill in a frame is also refused as
`covered:` when something in an enclosing document, such as a cookie dialog,
lies over the frame where the click would land. Replies keep the tab's url,
title and `context`, plus the `frame` that was acted in. The secret rules are
the same in a frame: `find` hides credential-like text, and `send` refuses
ambiguous matches without listing them. `desktop_browser` has no key action: an
attempt with `key`, `press` or `type` is refused with a pointer to `desktop_key`,
`fill` and `desktop_type`, and in `steps` it is refused before any step runs. Replies carry the page url and title and the element's value afterwards,
never a password's. A click on a checkbox, radio button or switch (`role=switch`,
`aria-checked`, `aria-pressed`), or on a label that controls one, also returns
`toggle` with its state `before` and `after` and whether it `changed`. A delivered
click with `"changed": false` hit something that did not toggle the control, as a
label without a handler can. The bridge is a worker operation: it needs the controller
lease and is refused while a person has control.

Use `context` (CLI `--context`) from `tabs` to select a stable browser target.
The integer `tab` index (CLI `--tab`) selects by the current ordering; supply
only one of these selectors. Once selected, a context stays selected across
tab reordering. If it closes, subsequent actions fail with `target_lost` rather
than selecting another tab, including after an explicit `close`. List tabs and
explicitly choose another context or index to continue; listing alone does not
change the selection. `open` with `new_tab` can also recover by creating and
selecting a new tab. Page-state replies include the context ID. These IDs track
tabs, not document versions: navigating within the same tab can change its
contents without changing the ID.

Browser waits and batches receive execution budgets that include their requested
waits and command replies; the transport waits five seconds longer than that
budget. Batches receive the sum of their step budgets. Expired queued requests
are refused before execution, and browser commands share the request deadline.
This does not cancel work already sent to Firefox. A lost mutation acknowledgement
returns `delivered: null` and `uncertain: true`; reconcile before retrying.
Acknowledged browser input or navigation keeps `delivered: true` when its page
read fails, with `observation_error`. Batches stop at either failure, preserving
the completed prefix and current result instead of continuing or resubmitting.
A disconnected transport still raises `DeliveryUnknown`; it cannot prove that
execution stopped. Desktop input, activation, UI actions, application launch and
configuration writes also raise `DeliveryUnknown` when an error follows the
start of mutation: a prefix may have executed. Validation failures before any
mutation remain ordinary errors. Reconcile the actual state before retrying;
there is no automatic rollback. These deadlines do not provide application
transactions or guarantee that an external effect happened at most once.

### Saving large text

`text` returns at most 8000 characters. For an API listing, a long table or any
text to be processed locally, `save` writes the page's visible text, or one
element's (`selector` or `text`), to `to_file` (relative paths are in the session
home, and the file is created 0600). The reply has `bytes`, `characters`, `sha256`
and the page's url and title. The file is the whole text or nothing, up to 8 MiB.
For JSON, Firefox shows a viewer: click `Raw Data` and save `pre`. `save` is not
for secrets (use `send`): its 64 KiB limit and minimal reply exist to protect a
value, not to bound data.

### Downloading files

`download` navigates the current tab to `url` the way a click on a download link
would, and waits until Firefox has finished writing the file (`timeout`, default
120 s, up to 600). The tab keeps its page. The reply is a receipt: the file's `name`,
its path (`file`, in the session's `~/Downloads`), `bytes`, `sha256` and `seconds`.
With `to_file`, the file is moved there as 0600 (relative paths are in the session
home; `overwrite` replaces an existing file, once the new one is complete). If the move
fails, the error names the complete file in `~/Downloads`. The URL is not repeated in the reply,
since download links often carry a signed query.

Firefox says which file belongs to the request, so another download that ends meanwhile
is not taken for it. If the URL loads a page that starts the download itself (a script, a
refresh or a frame), that file is the one. A Firefox without these events is watched through `~/Downloads`
instead: files already arriving there are left out, but start downloads one at a time.
If the URL loads a page instead (a login redirect, or another type Firefox shows itself), `download` says
so and nothing is saved. If fewer bytes arrive than the server announced, `download`
fails, names the partial file in `~/Downloads` and does not write `to_file`. Some servers
announce no length and end the file by closing the connection (HTTP/1.0, or 1.1 without
chunks). A cut-off transfer then looks complete even to Firefox, so the receipt adds
`completeness: "unknown: ..."`: check that the file opens, or compare its size or checksum
with the source. If the timeout passes mid-transfer, it says so: the transfer
continues in the background, and the download should not be started again. If a person
takes control meanwhile, the reply is `uncertain` and `interrupted`: the file may still
arrive, so look in `~/Downloads` first. Private sessions only.

A PDF that Firefox shows in its built-in viewer (served without
`Content-Disposition: attachment`) is saved too: `download` copies the viewer's copy
of the original file, the bytes the server sent, so the `sha256` matches the server's
file. Nothing is requested again. The receipt adds `content_type: "application/pdf"`
and `from_viewer: true`, and the tab is left showing the PDF. Called without `url`,
`download` saves the PDF the tab already shows, which also covers a PDF produced by
a form post or opened from a `blob:` URL; on a tab without one it refuses. In
`~/Downloads` the file takes the server's file name (else the URL's), with `(1)`,
`(2)` added rather than replacing a file, and is written 0600. The limit is 256 MiB;
for larger files, use `send` with `source="cookies"` and `curl`. A PDF embedded in a
frame of an HTML page, or shown by a site's own copy of pdf.js, is not taken from the
page: open or download its own URL.

```sh
uv run agent-desktop browser SESSION download --url 'https://site.example/files/1/download' --to-file course/notes.pdf
uv run agent-desktop browser SESSION download --to-file course/report.pdf  # the PDF the tab shows
```

### Moving secrets without reading them

Generated credentials (API keys, auth keys, OAuth client secrets shown once in a
dialog) should not pass through the agent's transcript. Do not read them with
`text` or a screenshot; use `send`:

```sh
agent-desktop browser SESSION send --selector 'pre.key' --to-file keys/tailnet
agent-desktop browser SESSION send --source clipboard \
  --to-command 'gh secret set TS_OAUTH_SECRET --repo OWNER/REPO'
```

The source is the one visible element matching `selector` or `text` (a field's
value, otherwise its text), or with `source="clipboard"` the session clipboard,
for example after clicking the page's Copy button. Surrounding whitespace is
removed. `to_file` creates a new 0600 file (relative and `~/` paths must stay in
the session home, and missing folders inside it are created 0700, as are up to
three missing levels of an absolute path without `..` inside a folder of yours
that neither your group nor others can write to, such as an agent's scratch
folder; `overwrite` replaces an existing one, which stays as it was if the new value
cannot be written). `to_command` runs in the session
with the value on stdin, and its output is discarded, since a command could print
its input. The reply carries only `bytes`, `sha256`, the `exit_status` and
`bytes_written` (how much of the value went to its stdin) for a
command, and a `prefix` of `reveal` characters (default 4, 0 for none) to check
that the right value was moved. A value shorter than 16 bytes, such as a PIN or a
one-time code, gets neither `sha256` nor `prefix`, since they would reveal it; a
prefix is at most a quarter of the value. If several elements match, nothing is sent and
the matches are not listed. With the effect ledger on, the file is reported as
changed with `"content": "hidden"`.

To find the element, don't run `find` or `wait` over the dialog first: give
`send` the selector directly (`--selector '[role=dialog] code'`). `send` refuses
anything but exactly one match without listing the matches.

As a second line of defence, `find` and `wait` items (and the element in
`click`, `fill` and `select` replies, the `now` value after them, the matches
listed for an ambiguous target and the text of a `covered:` cover) hide text
that looks like a generated credential. The run of token characters is replaced
in place by `<hidden: looks like a secret, N chars; use send>`, and the item
lists the changed fields under `hidden` (`"hidden": ["text"]`). A run is hidden
when it starts with a known credential prefix (`tskey-`, `ghp_`, `gho_`, `ghu_`,
`ghs_`, `ghr_`, `github_pat_`, `glpat-`, `sk-` including `sk-ant-`,
`sk_live_`/`sk_test_`, `xoxb-` and the other Slack forms, `AKIA`/`ASIA`, `AIza`,
`ya29.`, `1//0`, `npm_`, `pypi-`, `hf_`, `dop_v1_`, `SG.`, and JWTs starting `eyJ`), when
the text holds a `PRIVATE KEY` block, or when a part of it between `-`, `_`, `.`
or `~` is at least 20 characters long, switches between letters and digits at
least 3 times and has at least 3.5 bits of entropy per character, as random
base62 or base64 does. In `NAME=value` only the value is hidden, and in a URL the part
from a known prefix on, or the secret path of a Slack or Discord webhook. An item's `href`
keeps random ids, since links hold them often: there only these known forms and the values
of parameters named like a credential (`token`, `api_key`, `signature`, `code`) are hidden. A
one-time link with its token in the path is therefore not recognised; click it instead of reading it. Words, camel-case names, CSS classes and selectors,
relative paths, version strings and dates are kept. Pure hexadecimal (commit
ids, checksums, digests), UUIDs and absolute paths (a `/nix/store` hash) are
kept on purpose, since pages show them far more often than secrets and agents
need to read them, so a secret written only in hex or as a UUID is not hidden.
Random content ids (an IPFS CID) are hidden. Short random strings are missed
more often: about 1 in 6 random 20-character base62 strings and 1 in 35 of 32
characters pass. `text` and `save` are unchanged, since they are for reading
pages and are documented as never for secrets.

This keeps the value out of the agent's replies, the action trace, operation
records and effect reports. It is not confinement: the file belongs to the same
user, and a shell the agent controls can still read it. The clipboard source and
`to_command` are for private sessions only.

On a host session, `desktop_browser` uses your own Firefox if you started it
with `--remote-debugging-port=0` (Firefox then writes
`WebDriverBiDiServer.json` into the profile; `MOZ_APP_DATA` or the usual profile
roots are searched). The agent never starts or restarts it. It can read any
tab, but opens its own tabs in the background (`open` with `new_tab`) and acts
only there or in a tab named with `tab` or `context`; your current tab is left alone. This
uses your logins and does not move your pointer or keyboard, so it works while
you use the computer.

**Opting in on your everyday Firefox.** Only the `--remote-debugging-port`
command-line flag opens Firefox's BiDi port; no `about:config` preference or
environment variable does. `agent-desktop firefox-bridge` helps you do it on
demand rather than on every start:

- `status` says whether your default profile's Firefox runs, with a port, and
  whether its automation preferences are off.
- `setup` (once) appends `user_pref("remote.prefs.recommended", false);` to the
  profile's `user.js`. Without it, Firefox applies its automation preferences
  for every run under the port: Safe Browsing, tracking protection, the popup
  blocker and app and extension updates are off (set on the default branch, so
  they never reach `prefs.js` and end with the run; read from Firefox 162's
  `RecommendedPreferences.sys.mjs`). A `user.js` that is a link or read-only,
  as Home Manager writes it, is never changed: set
  `programs.firefox.profiles.<name>.settings."remote.prefs.recommended" = false;`
  there instead.
- `launch` starts Firefox with `--remote-debugging-port=0` (a random free port,
  written to `WebDriverBiDiServer.json` in the profile). It refuses while
  Firefox runs without a port, since a second start only opens a window in the
  running one: quit Firefox first (session restore brings the tabs back). It
  also refuses before `setup`. Nothing here quits or restarts your Firefox.

What it costs while the port is open (until you quit Firefox and start it as
usual):

- **Who can connect.** Firefox listens on 127.0.0.1 only and has no
  authentication. Web pages cannot connect: requests with an `Origin` header,
  or with a `Host` other than a loopback address, are refused unless
  `--remote-allow-origins` or `--remote-allow-hosts` say otherwise, so don't
  pass those. Any local process can, though: every process of yours (which can
  already read your profile), and also those of other users on the machine and
  of containers sharing the host network. Firefox takes one BiDi session at a
  time, so while an agent is connected others are refused. A random port only
  hides it from a guess, not from a port scan.
- **Sites see it.** Every page sees `navigator.webdriver` as `true` whenever the
  port is open, connected or not (checked with Firefox 162), and Firefox marks
  the window as remote-controlled. Some sign-ins (Google) and bot checks refuse
  such a browser: sign in before launching under the port, or in a normal start.

Without a BiDi port, `open` with `new_tab` still opens an `http` or `https` URL as a
new tab of your running Firefox (`firefox --new-tab`, as a link from another app
would). The reply says the tab cannot be read or driven. Firefox picks the window
for the tab, and that window may stay in the background or on another workspace: on
Hyprland 0.57.1 it did not come forward. A host screenshot taken within a second of the agent's own input
waits up to a second for the screen to settle, so a workspace switch is not caught
halfway.


#### A site's cookies for a shell tool

Some downloads are better done outside the browser, such as a long video with
`yt-dlp` or many files with `curl`. `send` with `source="cookies"` and
`site="example.com"` writes the browser's live cookies for that site, its subdomains
and the parent domains it would send cookies to, as a Netscape `cookies.txt`.
Session-only cookies are included, which Firefox keeps in memory rather than in
`cookies.sqlite`. The reply has only the count, bytes and digest:

```sh
uv run agent-desktop browser SESSION send --source cookies --site video.example --to-file cookies.txt
yt-dlp --cookies ~/.local/state/agent-desktop/profiles/NAME/home/cookies.txt URL
```

The file is a login (0600). It may stay on disk for the length of a long job
(for example a multi-hour download), outside the repository or in a gitignored
path, and must be deleted when the job ends. This replaces copying a profile's
`cookies.sqlite` or session-restore files by hand, which an agent did in a field
report. Private sessions only. The person's own Firefox is never exported.

## Action sequences

`desktop_actions` (CLI: `agent-desktop actions SESSION '[...]' --observation TOKEN`)
runs up to 50 steps such as `{"action": "click", "x": 10, "y": 20}`,
`{"action": "type", "text": "hello"}` or `{"action": "wait", "title": "Saved"}`.
Pointer moves, drags, scrolls and window focus are steps here (MCP has no separate
tools for them): `{"action": "move", "x": 300, "y": 200}` (hover),
`{"action": "drag", "x": 300, "y": 400, "to_x": 900, "to_y": 400}`,
`{"action": "scroll", "dy": 3, "x": 640, "y": 360}` and
`{"action": "focus", "window": "WINDOW_ID"}` (ids from `desktop_windows`; on Hyprland a
window on another workspace brings that workspace up).
A double click is one step, `{"action": "click", "x": 300, "y": 200, "count": 2}`
(`desktop_click(count=2)`, CLI `click --count 2`): its two presses are about 0.08 s
apart; GTK and Qt allow 0.4 s. Two separate clicks may or may not join, because each
waits for its own checks. Windows and focus are checked before the first press only. A
double click within 0.5 s of another click waits that long first, so that it does not
count as a third press.
A `ui_action` step names its UI action as `name`, because `action` names the step:
`{"action": "ui_action", "node": "n5", "name": "set_text", "text": "Ada"}`.
Each input step is sent only while windows, focus and output match the state right
after the previous step (or the given screenshot token); otherwise the run stops
and reports the step and reason. `wait` and `focus` steps expect a change and take
a new baseline. Popups and changes inside a window are not detected, so verify the result:
`screenshot=true` appends the settled screen after the last step that ran.
A `wait` or `expect` with arguments that can never work, such as `seconds` above 30, is
refused before the first step runs.

### Screenshots between steps

A `{"action": "screenshot"}` step returns the screen at that point too, for example a
file dialog before the next steps close it:

```json
[
  {"action": "key", "key": "ctrl+o", "expect": {"title": "Open"}},
  {"action": "screenshot"},
  {"action": "type", "text": "/tmp/report.odt\n"},
  {"action": "wait", "title": "report.odt"}
]
```

- **Options.** `region` and `scale` as for `screenshot`. Without them it shows the whole
  screen; over MCP at the scale of the screenshot you planned from. It is taken once the
  screen is still, like `screenshot=true`. With a `region` only that part has to be
  still, so on a screen that never stops changing (a video, an animated page, your own
  desktop), a last step with a region is up to 3 s faster than `screenshot=true`. It has
  an observation token too.
- **Number.** At most 4 in one call, plus the final `screenshot=true` one. More are
  refused before anything runs.
- **Order.** `screenshots` lists them by `step`. The MCP reply has the images in that
  order, then the final screen; `image` is an entry's position. The CLI gives paths only.
- **Size.** MCP sends up to 4 MiB of these PNGs, newest first and always the newest. An
  entry that did not fit has `image_omitted` and its `path`.
- **Failure.** If a later step stops the run, the screenshots already taken are returned.
- **Tokens.** Only the last screen in the reply can have an `observation`: the final one,
  or a `screenshot` step that ended the list. Later steps' coordinates stay in the
  screenshot whose token you passed.
- **Guards.** You have not seen these images while the run goes on, so they allow nothing:
  a window that opened is still a surprise to the next input step (use `wait` or `expect`
  for it), and after a person had control you must look first in a separate call.

Durable operations (below) refuse this step.

### Guarded steps

Any step can carry `expect`, conditions in `wait` form (title, app_id, gone,
element, role, text, state, exact, stable_ms, timeout; default timeout 5 s)
that must hold after the step:

```json
[
  {"action": "ui_action", "role": "text", "state": "editable",
   "name": "set_text", "text": "https://example.org/hook"},
  {"action": "ui_action", "element": "Save", "role": "push button", "exact": true,
   "name": "press", "expect": {"element": "Saved", "timeout": 10}}
]
```

If an expectation fails, the run stops with `"expectation": true`; that step
counts as done, later steps are not sent. A `ui_action` step can name its
target (element, role, state, exact, window, app) instead of a node id.
The target is looked up when the step runs and must match exactly one visible
element (one with the whole name wins over substring matches); otherwise
nothing is sent and the run stops, listing what matched. `timeout` on
`desktop_actions` (CLI `--timeout`) bounds the whole run. Element conditions
need the accessibility tree, so private sessions only.

`wait` (and expectations) accept `state`: checked, unchecked, enabled, disabled,
focused, selected, expanded, collapsed, editable, pressed, busy or idle, and
`exact` to match the whole element name. Listings mark controls that cannot be
used now as `disabled`. `press` also works on check boxes and radio buttons
that only offer `check` (Chromium).

## Durable operations (experimental, private sessions)

Long sequences can run independently of a CLI or MCP connection. Submission
returns an operation ID and `state: submitted`; it does not claim input delivery.
Use the CLI's `operation` command with `start`, an actions list and
`--kind actions` (the guarded action steps above) or `--kind browser` (up to
30 browser steps). The MCP tool `desktop_operation` was removed on 2026-11-26.

```sh
uv run agent-desktop operation SESSION start --kind browser \
  --actions '[{"action":"wait","seconds":2},{"action":"click","selector":"#save"}]'
uv run agent-desktop operation SESSION status --operation-id ID
uv run agent-desktop operation SESSION cancel --operation-id ID
# List summaries, including IDs when a submission reply was lost:
uv run agent-desktop operation SESSION status
```

Status and cancellation use local files and stay responsive while the worker is
busy. One operation runs per session. The controller lease, human takeover gates,
observation guards and browser target identity still apply. A helper holds an
extended lease during execution, then restores the named caller's original
duration or releases its temporary lease. Session destruction cleans up the
helper using the session process token. If the helper is killed, the next status
read that finds it gone gives back its lease, as its own cleanup would: a temporary
lease is released, and a named caller's goes back to its own duration. The record
shows this as `lease_cleanup` (`complete`, `not_held` or `unknown`). Nothing is
replayed, so reconcile recorded input before acting again. A helper killed with a
step in flight ends `delivery_unknown` and that step `uncertain`. Killed with no
step in flight (between steps, or while a delivered step's expectation or
observation was read) it ends `stopped`, with delivery as recorded; a job that
holds keys stays `delivery_unknown`, since its keys are released after the last
step. Killed during its checks or its lease cleanup, it keeps the state its steps
reached, with `verification: unknown` if checks were requested. A cancel or a
takeover that arrives during the checks leaves the steps' state alone: the checks
still run, and those the person's control refuses are `unknown`. If `lease_cleanup` is
`unknown`, release that recorded controller explicitly with `--controller
CONTROLLER lease SESSION --release`.

Each step retains its request, dispatch state, acknowledged result and available
observation evidence. States distinguish `completed`, `stopped`, `cancelled`
and `delivery_unknown`. Cancellation requests stop future dispatch once in-flight
work replies; they cannot undo input or interrupt a Firefox command already
running. Human takeover requests also wait behind the synchronous worker.
An uncertain step remains unknown even when cancellation was requested. There
is no automatic retry, replay or resume: reconnect, inspect and reconcile first.
`timeout` (up to 600 seconds) prevents new steps after the run budget; already
issued requests can take longer to finish.

An optional `predicates` list (CLI `--predicates`, at most 20 scoped checks)
is validated before submission and evaluated after dispatch with the same
controller. Its `verification` is separate: `satisfied`, `violated`, `unknown`
or `not_requested`. `state: completed` means the sequence executed, not that
the task succeeded; checks describe their recorded scope and time only.

A job with an invalid key name in any step is refused at submission: nothing runs and
nothing is recorded, since the name may be a password sent as a key by mistake.

Records retain typed action data in private session state. Keep exports private:
`uv run agent-desktop operation SESSION status --operation-id ID > evidence.json`.
The latest 32 operation records are retained per session; older terminal records
expire on submission. Requests are capped at 64 KiB, predicates at 16 KiB, each
step/check result at 4 KiB and each record at 512 KiB. Evidence truncation is
explicit; a truncated check is unknown. Missing, malformed or contradictory
status evidence is unknown and cannot justify repeating input.

## Effect ledger (experimental)

Create sessions with `AGENT_DESKTOP_EFFECTS=1` in the environment of the CLI or
MCP server (and optionally `AGENT_DESKTOP_EFFECT_DIRS=/abs/dir:/other` for
directories outside the session home). Replies to input, launch, focus,
`ui_action` and action sequences then include `effects`: files written in the
session home (documents under `files` with a short line diff, OpenDocument
spreadsheet cells as `Sheet!B2: value [formula]`, application state under
`app_state` or as per-directory counts), windows opened, closed or retitled,
focus changes, and processes started or exited. Caches, locks and temporary
files are only counted (`noise_files`). INI-style files report changed keys
(`keys: ["[server] port: 8080 → 8443"]`) instead of a line diff. With
accessibility, `ui` lists what changed in the focused window: elements
`added`, `removed` or `changed` (for example a field's new text or a status
message), or for a different window its first elements under `now`. In a
browser only the page is compared. The report waits up to 0.8 s for the first
UI change, because applications such as Chromium update their tree a few
hundred milliseconds after input; it adds roughly 0.3 s per action on a page
of about 200 elements (`AGENT_DESKTOP_UI_DELTA=0` turns it off).

Applications often write after the reply. `desktop_effects(session, effect_id)`
(offered by an MCP server started with `AGENT_DESKTOP_EFFECTS=1`) reports everything since that action, and `wait_for_file="~/*.ods"` (or an
absolute glob) waits until a matching file has been written and gone quiet. An
empty report means nothing was observed in that window, nothing more: effects
outside the watched directories, in memory, in binary stores such as dconf, or
over the network are not seen. Research notes and measurements:
[docs/research/2026-10-08-effect-ledger.md](research/2026-10-08-effect-ledger.md).

File reports are observational: repeatedly reading an action does not consume
its baseline. Files with unavailable history report `change="baseline_unknown"`
instead of being called newly created. A current existence read that fails reports
`current_unknown`. Reports may change as later writes arrive; they compare the
currently readable file with the retained pre-action observation.

`file_coverage` describes each watched root, including queue overflow,
registration/traversal/read failures (a total count and at most 32 recent details),
and the monotonic `expired_before` watermark. `complete` means that these known
event-collection gaps were not encountered in the requested interval. It does
not establish exhaustive filesystem coverage: event timestamps are receipt times,
watch installation has races, and files outside the roots remain outside scope.
Any retention loss conservatively expires comparisons for older intervals;
`incomplete` flags affected reports. Expired/unknown action IDs raise an error.

Per root, the recorder retains at most 8,192 events, 2,048 versioned paths,
2,048 pending paths, six versions per path and 4,096 directory watches, with a
32 MiB retained UTF-8 payload budget (plus bounded object overhead). After path eviction, missing history stays unknown
even for newer actions; it cannot safely establish absence. Action IDs retain
at most 200 records. These are bounded defaults, not a long-session reliability
claim.

Document entries expose `document_coverage` and `baseline_document_coverage`
when either extraction is unavailable or limited. OpenDocument extraction reads
ZIP `content.xml`, or flat XML for `.fods`, with a 16 MiB file/decompressed XML
limit, at most 100,000 XML elements and nesting depth 128. DTD/entity
declarations and UTF-16 XML are rejected. Repeat counts above one billion are
unsupported. Canonical extraction
limits repeated populated rows/columns to 1,000, output to 20,000 lines and
256 KiB characters; ordinary UTF-8 text reads are limited to 256 KiB bytes.
Partial equal extracts are never labelled unchanged. Full equal OpenDocument
extracts report `canonical text unchanged`, which covers only extracted text. Canonical
paragraph/cell text does not cover all document formatting, embedded objects or
application state. Diffs themselves remain shortened summaries.

## Effect atlas (experimental)

`scripts/effect_atlas.py APP` learns which configuration key each menu toggle
and preferences check box of an application changes, by clicking each once in
fresh private sessions, and verifies every entry. With `AGENT_DESKTOP_ATLAS`
pointing to a directory of atlas files, the MCP server offers
`desktop_atlas(query, app)` (where a setting is and which key it changes) and
`desktop_set(session, app, control)`, which writes a verified entry into a
private session's configuration without the GUI. Some applications apply such
a change while running, others at their next start; check the result.
`desktop_set` refuses host sessions, needs the session's controller lease like
any input, is refused while a person has control, and writes nothing when a key
no longer holds the value the change was learned from (for example a plugin list
another control already changed). Details:
[docs/research/2026-10-09-effect-atlas.md](research/2026-10-09-effect-atlas.md).

## Taking control (logins, 2FA, CAPTCHAs)

An agent that reaches a login page calls `desktop_request_human` with a reason
instead of asking for your password. `agent-desktop list` shows the pending request.
Take the session yourself:

```sh
uv run agent-desktop take SESSION
```

This opens an interactive viewer on a separate Unix socket. While you hold control,
the session refuses the agent's desktop tools (input, focus, launch, window
listing, screenshots and UI listing). This is cooperative routing, not a
confidentiality boundary: a read-only observer that is already open keeps
streaming, logs stay readable, and any process running as your user, including an
agent with shell access, can reach the session's sockets or call `release`. Treat
takeover as protection from the agent's tools, not from a hostile process. Closing the viewer (or `agent-desktop release
SESSION`) hands control back; the agent must then take a new screenshot before any
input, and all earlier observation tokens are stale. The agent can wait for this
with `desktop_control(session, wait_seconds=...)`; release is a cooperative user handoff, not an authentication check.
Some sites refuse to sign in to a remote-controlled browser. Google answers "this
browser or app may not be secure", because Firefox under the bridge sets
`navigator.webdriver`. For a login, the agent asks with `desktop_request_human(...,
login=true)`. When you take control, the bridged Firefox is closed and reopened on
the same profile and page without the remote agent, so you sign in to an ordinary
browser. When you release control, that Firefox is closed by its window, so that it
saves its cookies, and started again under the bridge. A login without "Remember
me" usually lives in session-only cookies, which Firefox keeps only in its session
store and which the bridged Firefox does not restore. Between the quit and the
restart they are therefore written into the session profile's own `cookies.sqlite`
as persistent cookies that expire 24 hours after the release (the same rule as
`import-cookies`); the person's own Firefox is never touched. After that they are
gone, and the site may end the login sooner, so ticking "Remember me" is still the
way to keep a login across days. `desktop_control` then reports `last.browser`,
either `{"restarted": true, "url": ..., "kept_session_cookies": N}` or the error
with a recovery step, and the agent finds its tab again with `tabs`. When N is
above 0 it also carries `session_cookies_expire` and `session_cookies_from` (the
session store file they came from). `session_cookies_note` says what went wrong
when Firefox did not quit cleanly (then cookies set after its last periodic save
may be missing), no fresh session store was saved, or a file was unreadable;
these never stop the restart. The take reply's
`login_browser` says whether the swap happened (`"swapped": false` with a reason when
no bridged Firefox was running). The viewer starts first, so if it fails, the bridged
Firefox is left as it was. A request without `login=true`
while a bridged Firefox is open carries a `hint` saying so. If a site still refuses,
use the clean-profile `import-cookies --from` route under
[Bring a login from your own Firefox](#bring-a-login-from-your-own-firefox).
Taking control does not wait for a long browser wait to finish. `take` leaves a
marker that a waiting worker checks every 0.1 s, so the wait stops and control
passes at once. A durable job stops at that step, which is recorded as `failed`
with the reason, since nothing was sent. Input already sent before the takeover
is not undone. A slow `open`, a `send` to a command and a long `type` also give
way within about 0.1 s, but they had already begun, so they are reported as
uncertain with `interrupted`: the page may still finish loading, the command is
killed while it runs and may have partly run (`bytes_written` and the error say
how much of the value was written to its stdin, which can be part of a value
over the 64 KiB pipe buffer), and typing says how many characters were
sent before it stopped. An accessibility read (`desktop_ui`, a `ui` check or
target lookup) stops between elements and is refused with `HumanControl`; a job's
check that was stopped this way is `unknown` with the reason
`human_control: observation interrupted`, never `violated`, since a partial tree
is not evidence.
If you choose another way (e.g. your own screen), the agent withdraws the request
with `desktop_request_human(session, withdraw=true)` (CLI: `request-human SESSION
--withdraw`) and keeps the session; a takeover already under way continues until
you release it.
The session's clipboard is never copied to your host. `take --paste` sends your
host clipboard into the session (e.g. a password from your password manager);
without it nothing is transferred. `desktop_request_human` and `desktop_control`
return both commands (`take_command`, `paste_command`). Whenever control returns, the session's
clipboard and primary selection are cleared first, so a pasted secret is not left
for the agent; if clearing fails, control stays with you and `release` reports
the error (`release --force` hands back anyway). The session keymap is US, so
characters missing from that layout may not reach the session when typed
(pasting avoids this).

To keep a website login after the browser closes, tick its "Remember me" box.
Some sites, such as freedesktop.org GitLab, have a separate one for "sign in
with" buttons; otherwise the login is a session cookie that the browser drops
on exit, even in a saved profile.

Applications start in the session's private home directory unless `launch`
is given an absolute `cwd`; the CLI passes your current directory, so relative
paths on its command line work as in a shell. They never inherit the directory
the session happened to be created from. Unguarded sessions inherit the rest of your
environment, except variables whose value is a single path inside your home
directory (for example `MOZ_APP_DATA`, `GNUPGHOME` or `ZDOTDIR`), which would
otherwise send applications to your own files; `status` lists their names as
`home_removed_variables`. Colon-separated search paths such as `PATH` are kept.
Firefox always gets a profile in the session home (`~/.mozilla/agent-desktop`),
because a wrapper can hard-code your own profile directory: home-manager does
this with `MOZ_APP_DATA`. A `firefox` shim first on the session's `PATH` adds
`--profile` unless the arguments already choose one (`--profile`, `-P`).
Applications that start Firefox by absolute path bypass the shim.

## Virtual machines in a viewer

A virtual machine's viewer (`virt-viewer`, for example) is one window to the desktop:
`desktop_ui` lists nothing inside it, a window or title wait can't see what the machine
does, and an `observation` token does not cover it.

- The first click may only give the viewer focus. Click once, check, then type.
- Viewers pass on key codes, which the machine reads through its own keyboard layout.
  `type` and `key` use US positions there, so set the machine to a US layout; characters a
  US keyboard lacks arrive as others or not at all, and `type` warns about them. On a
  Hyprland host with another layout, only chords with `logo` keep the host's positions.
- Window shortcuts such as `alt+F4` can reach the viewer instead of the machine.
- The viewer can lag behind the machine: text just typed may miss its last characters in the
  picture. Look again before correcting it.
- Enlarging a region does not sharpen small text the viewer has scaled down. For exact text,
  use the hypervisor's screenshot or zoom in inside the machine.
- Where the hypervisor has its own keys and screenshots, prefer them: with libvirt,
  `virsh send-key` and `virsh screenshot`. They need no focus and also work in a boot menu.

## Your own screen (host session, experimental)

When you ask an agent to do something on your screen ("open Firefox and go to
the settings page"), it can request a host session. A notification says for how
long and quotes the agent's reason on one line: click it to allow, dismiss it to
decline. From a terminal, use
`agent-desktop host approve` or `agent-desktop host deny`; the reply repeats the
reason and the minutes, and `approve --minutes 5` allows less time than was asked.
While one request waits, a different one is refused. Without `notify-send`
there is no notification, and the `pending` reply tells the agent to give you those
commands. Without a Wayland desktop (a container, SSH, CI) the request is refused at
once. After you allow it, the agent uses
the normal tools on your real desktop until the session expires (default 15
minutes, at most 240) or is destroyed. Every reply to the request, including
`pending`, has `browser.dom`: whether your Firefox runs with a BiDi port, so the
agent knows before approval whether it can use your browser through the DOM.
Without one, `browser.detail` gives the agent the `firefox-bridge` commands to
offer you; with one but without `setup`, `browser.prefs` asks it to tell you
that Safe Browsing and the like are off until Firefox restarts.
If an extension in your default Firefox profile takes key presses outside text
fields as commands (Tridactyl, Vimium, Vim Vixen or Surfingkeys, active in
`extensions.json`), `browser.keys` names it and tells the agent to type only into a
field it clicked and to avoid page shortcuts such as `ctrl+f`.

If your MCP client already asks you before each `desktop_request_host` call,
you can make that question the only one: set `AGENT_DESKTOP_HOST_APPROVAL=client`
in the MCP server's environment. The session then starts as soon as the call runs,
with no notification, no `host-request.json` and so no `host_requested` event. Set
it only when the client really asks for that tool, even in modes that skip its
other prompts (see [Integrations](INTEGRATIONS.md#asking-in-claude-code)): with it
and no such prompt, an agent gets your screen without asking. While another client's
session runs, that question is not enough, since it does not say that session would
end: the normal request follows. If the client's question does say so, set
`client-takeover` instead, and allowing it ends that session. The CLI ignores the
variable.

```sh
agent-desktop host start --minutes 10   # for CLI use: prints the session and its key
agent-desktop host status               # session, seconds_left and any waiting request
agent-desktop host stop                 # end it now (bind this to a key if you like)
```

- **Clicks on a session's own controls.** A shell that shows the session, such as a
  caption with a Shrink button, can run `agent-desktop host continue` for a click there.
  That input then does not make the agent wait or look again, if you stop using the
  computer within a second. A changed focus still does.
- **You come first.** When you use the mouse or keyboard, agent input is refused
  for about 3 seconds after your last activity ("UserActive", nothing sent).
  Activity is noticed after a 0.3 s pause in the agent's input, so a fast burst of
  agent steps can finish before it stops. Long typing pauses about every 200
  characters to look for it, and also stops when another window takes the focus.
  The look during typing needs ext-idle-notify version 2; labwc 0.7 (Ubuntu 24.04)
  has version 1, and there your activity is noticed only between requests. Input
  that carries the observation
  token of a screenshot taken before your activity is refused too; the agent
  must look again. The new screenshot's token can be the same string when the
  windows did not change; it is still the one to use.
- **Stop and expiry are prompt.** `host stop` and the time limit also end typing or
  a browser batch already under way. The reply says how much was typed.
- **Session files.** `session.json` holds the session's control token and is
  readable only by you (mode 0600).
- **Locked or dark screen.** While a screen locker runs (hyprlock, swaylock,
  gtklock, waylock, i3lock) or Hyprland reports every display off, input is
  refused ("ScreenUnavailable", nothing sent).
- **Notifications.** You get one when the session starts and ends.
- **Stays awake.** The session holds a logind idle inhibitor (`systemd-inhibit
  --what=idle`), so idle locking, screen blanking and idle suspend wait until it
  ends or expires; it is released with the session, even if the worker is
  killed. Lid close and manual suspend still work. Set
  `AGENT_DESKTOP_HOST_KEEP_AWAKE=0` to disable it.
- **Your windows stay open.** Applications the agent starts open through your
  desktop (`hyprctl dispatch exec` on Hyprland, otherwise `systemd-run --user`).
  Ending the session never closes your windows.
- **Not available:** takeover, viewers, `request_human` and semantic UI (the
  accessibility bus belongs to your desktop). Use a private session for those.
- **Waiting:** a live desktop rarely stops changing (clocks, terminals, video),
  so `stable_ms` waits usually time out. Wait for a window title or app id;
  element waits use the accessibility tree, which host sessions do not read.
- **Screenshots** show your whole screen, including notifications and other
  windows, and the agent's model provider receives them.
- **Requirements:** a wlroots-style Wayland desktop with virtual keyboard and
  pointer, foreign-toplevel, screencopy and ext-idle-notify (Hyprland, Sway,
  labwc), and a single monitor at scale 1 (for now).

### Each agent needs its own approval

An approval is for the client that asked, not for every agent on the computer.
Approving creates a random key. The MCP server that asked keeps it in memory; the
session refuses screenshots, window lists and input without it
(`HostNotApproved`, nothing sent). Only `status` and `destroy` work without the key.

- **The same agent asks again** during its session: it gets the session back with
  no new prompt. The time limit does not change.
- **A second agent asks:** you get a new prompt. It says that your screen is in use,
  until when, and that allowing ends that session. Only one host session runs at a
  time. If you allow, the first session ends and the second agent's starts; the first
  agent must ask again. If you decline or do not answer, the first carries on. If a
  different session has started since you were asked, your answer does not end it and
  the agent must ask again.
- **What counts as one agent:** one MCP server process. Subagents that share their
  parent's server share its approval. A restarted server has lost the key and is a new
  client: it must ask, and the prompt says that a session is still running. Until you
  answer, that session stays until it expires or you run `host stop`.
- **From the command line** each command is a separate process, so `host start` and
  `host request` print `host_key`. Set `AGENT_DESKTOP_HOST_KEY` to it for the commands
  that use the session. A repeated `host request` without the key is a new client.
- **`host start`** allows the caller, not the next agent that asks. It is refused while
  a session runs. As before, it answers a request that is waiting.
- **`host approve`** answers the waiting request (`host status` shows it) and is refused
  when there is none, for example because it lapsed.
- **`host stop`** needs no key and ends the session whoever it is for. An agent's
  `desktop_destroy` is refused for another agent's host session.

This stops an agent from using another agent's approval through these tools, by
mistake or by naming its session or controller id (anyone can claim a controller id;
the key has to be known). **It does not protect against a hostile program.** Sessions
are not a sandbox: every agent with a shell runs as your user. It can run
`agent-desktop host approve`, `host start` or `host stop`, edit the request file, read
saved screenshots or another process's memory, or use your compositor without Agent
Desktop. If an agent should not be able to, do not give it an unrestricted shell.

## Guarding the host

Applications in a session run as your user. A panel button, widget or script can
therefore still power off the machine, change Wi-Fi or kill your processes
(`pkill` matches processes outside the session). `create --guard-host` (MCP:
`desktop_create(guard_host=True)`) points the session's system bus at a
non-existent socket and puts refusing stand-ins first on `PATH` for common
host-affecting commands (systemctl, loginctl, shutdown/poweroff/reboot, nmcli,
bluetoothctl, rfkill, brightnessctl, powerprofilesctl, tailscale, mullvad,
udisksctl, pkill, killall, hyprctl, swaymsg). It also removes credential
variables inherited from your environment (SSH and GPG agents, Kerberos, cloud
prefixes such as `AWS_`, and names containing TOKEN, SECRET, PASSWORD or
API_KEY); `status` lists their names. Refusals are written to `guard.log`,
which `logs` returns. This prevents accidents; it is not a
security boundary, since absolute paths and other mechanisms still reach the
host.

### GPU rendering

GTK 4 applications render in software in every session (`GSK_RENDERER=cairo`,
override with `AGENT_DESKTOP_GSK_RENDERER`); without it, layer-shell panels came
up blank.

The compositor also renders in software by default (`pixman`). It then offers
applications no GPU buffers, so OpenGL applications fall back to software
rendering (llvmpipe) as well. To use a GPU, set `AGENT_DESKTOP_RENDERER=gles2`
(or `vulkan`) and choose the render node with `AGENT_DESKTOP_RENDER_DEVICE`, for
example `/dev/dri/renderD128`. `agent-desktop doctor` lists the accessible nodes
with their drivers; on a machine with two GPUs, name one, since the node wlroots
picks by itself may be one it cannot use. Invalid values are refused at
`create`, a render node set for your own desktop (`WLR_RENDER_DRM_DEVICE`) is
not inherited, and `status` reports the session's renderer. `agent-desktop create
--renderer gles2 --render-device /dev/dri/renderD128` and the same `desktop_create`
arguments set this for one session and override the variables. A GPU renderer also needs
the Mesa matching the runtime, supplied by the server's environment on systems such as
NixOS. Testing a compositor or shell inside a session generally needs one; give the nested
compositor its own headless output if its window stays blank.

On NixOS with the Nix runtime, the compositor must load the Mesa drivers of the
runtime's own nixpkgs pin, not the system's. Otherwise it exits with `EGL_EXT_platform_base
not supported` or `Failed to create GBM device`, and `create` says so and suggests
retrying without a renderer. A host profile that sets
`__EGL_VENDOR_LIBRARY_FILENAMES` to the system Mesa causes the first of these. Give the
MCP server (or the CLI) these two variables:

```sh
rev=$(python3 -c 'import json; print(json.load(open("runtime/nix/flake.lock"))["nodes"]["nixpkgs"]["locked"]["rev"])')
mesa=$(nix build --no-link --print-out-paths "github:NixOS/nixpkgs/$rev#mesa")
export __EGL_VENDOR_LIBRARY_FILENAMES=$mesa/share/glvnd/egl_vendor.d/50_mesa.json
export GBM_BACKENDS_PATH=$mesa/lib/gbm
```

The Intel node worked with these on 2026-11-11. An NVIDIA node used the proprietary
driver once the variable was unset, and needs no Mesa. `agent-desktop doctor` names
each node's driver.

In a guarded session, `hyprctl` is allowed when it reaches a Hyprland started inside
that session. The session's own runtime directory is too deep for Hyprland's socket
paths (Unix sockets allow about 108 bytes), so start the nested instance with a short
private `XDG_RUNTIME_DIR`, for example `mktemp -d "/run/user/$(id -u)/q.XXXX"`, and
call `hyprctl` with the same one. `hyprctl` is refused when that directory's `hypr`
resolves to the host's (the runtime sessions are made in, or `/run/user/<uid>`), when
the instance it would use (`HYPRLAND_INSTANCE_SIGNATURE`, or `--instance`/`-i`) has no
socket there or contains `/`, or when an instance directory there links elsewhere.

## Activity summary

`agent-desktop activity [SESSION] [--days N]` summarises the action traces of one session or
all of them: calls by operation, error types, sessions by mode, and how input and
screenshots were made. It holds counts only, never arguments, text or window titles.

A browser batch that stops early is not a tool error, so it is counted separately:
`browser_batches_stopped` with `browser_stops_by_reason` (`ambiguous`, `missing`,
`disabled`, `wait_unmet`, `load_failed`, `deadline`, `target_lost`, `uncertain` or `other`), and
`uncertain_deliveries` for steps whose delivery is unknown. `browser_waits_fixed`,
`browser_waits_for_condition` and `browser_fixed_wait_seconds` show how much time
went into fixed pauses rather than waiting for a text, a selector or the page to
settle (a `wait` with none of them counts as a condition). Traces written
before 2026-11-11 do not record these.

## Events for shells and notifiers

`agent-desktop events [--session SESSION]` prints the current state as JSON lines:
sessions, pending requests for you, who holds control, and a pending host request.
With `--follow`, it then prints changes as they happen, so a desktop shell or
notifier can show them. Examples are `human_requested` with the agent's reason and a
`take_command` that runs as printed, `control_returned`, `host_requested` with
`approve_command` and `deny_command`, `operation_finished`, `batch_stopped` and
`step_uncertain`. A host session's `session_ready` also carries its reason, when it
expires, a `stop_command` and `client_pids`, which tell a shell which chat is using
your screen. You answer with the usual verbs (`take`, `release`, `host approve`,
`host deny`); the stream itself approves nothing. It reads only files the runtime
already writes and never prints typed text, page text, titles, URLs or arguments.
The fields are listed in [the event contract](project/EVENT_CONTRACT.md).

## Saved logins (profiles)

By default everything in a session is deleted at `destroy`. To keep a login, create
the session with a named profile:

```sh
uv run agent-desktop create --profile github     # MCP: desktop_create(profile="github")
uv run agent-desktop profiles                    # list, size, whether in use
uv run agent-desktop attach-profile SESSION github  # MCP: desktop_profiles(session=..., attach="github")
uv run agent-desktop profile-note github "signs in to Google as the project account"
                                                 # MCP: desktop_profiles(profile="github", note=...)
uv run agent-desktop delete-profile github       # permanently remove saved logins
```

The profile becomes the session's `HOME` (and so its XDG config, cache and data),
stored under `$XDG_STATE_HOME/agent-desktop/profiles/NAME/home` with mode 0700.
Only one session can use a profile at a time. `profiles` shows the holding session
and how long it has been idle (`held_by`), and a refused `create` names it, so a
session that an agent forgot to destroy can be found. Teardown first closes every window
as a person would and waits briefly, so browsers write cookies before the
compositor stops; applications still open after that are terminated. Profiles
hold login cookies and tokens on disk, readable by any process running as your
user and by any agent given that profile; they are never your personal browser
profile. Deleting a profile is CLI-only.

A private session protects your screen, not an application's data. An application
launched with its own data folder (for example `anki -b ~/.local/share/Anki2`, or a
program reading your home directory) changes that data for real. Do this only when
the task asks for it. Close the application properly before `destroy` so it saves,
and prefer a copy of the data folder for experiments.

### Profile notes

A profile can carry a one-line note, up to 200 characters, saying what it is for,
for example which account a site signs in as. `profiles` and `desktop_profiles`
list it as `note`. `profile-note PROFILE TEXT` sets it, and `profile-note PROFILE`
(or `--clear`) removes it. MCP: `desktop_profiles(profile=..., note=...)` sets it
and an empty `note` clears it; it cannot be combined with `session` or `attach`.
Whitespace is collapsed to one line.

The note is stored as `profiles/NAME/note` (mode 0600) beside the profile's `home`,
so applications in a session cannot see it, and deleting the profile removes it.
It is not a secret store: do not put passwords or codes in it. Agents check the
note before picking an account in a site's chooser. If a site offers several
accounts and no note says which, they ask the person, then record the answer.

### Add a profile to a running session

A session created without a profile can be given one later, when a site turns out
to need a saved login. `attach-profile` (MCP: `desktop_profiles` with `session`
and `attach`) makes the profile the session's home for applications started
afterwards, so a Firefox started next uses the profile's cookies and settings, and
`destroy` releases the profile as usual. It is refused, with nothing changed, when:

- the name is invalid, or the session is a host session or already has a profile
  (a session keeps one profile for its life);
- another session holds the profile (the refusal names it);
- any application of the session is still running. A running browser keeps the old
  home and its files, so it is not restarted for you: close it (or let it exit),
  then attach and start it again.

Files already written to the session's old home are not copied to the profile, and
it is deleted at `destroy` as before. The session's own background services (its
private bus) keep the old home, so a service they start on demand may still write
there. If a login was done before attaching, it is lost: attach first, then log in.

### Bring a login from your own Firefox

If you are already signed in to a site in your own Firefox, copy that site's
cookies into a profile instead of logging in again:

```sh
uv run agent-desktop import-cookies shop --site shop.example --site login.example
uv run agent-desktop create --profile shop
```

It reads your default Firefox profile's `cookies.sqlite` (from `profiles.ini`,
or `--from DIR`) as files on disk: your screen, input and running Firefox are
not touched and Firefox need not close. Only cookies whose host is a named site
or one of its subdomains are copied, into the profile's Firefox
(`~/.mozilla/agent-desktop`, mode 0600); existing ones are replaced. The reply
lists the count and hosts, never values. The profile must not be in use. It is
CLI-only on purpose: you choose what leaves your browser, not the agent.

Session-only cookies (a login without "Remember me") are not in
`cookies.sqlite`: Firefox saves them in its session store,
`sessionstore-backups/recovery.jsonlz4` while it runs and `sessionstore.jsonlz4`
after a clean shutdown. The import copies the newer of the two to the same
private temporary directory, decodes it and copies the named sites' session
cookies too. Firefox reads only persistent cookies from `cookies.sqlite`, so
each one is written as a persistent cookie that expires 24 hours after the
import. Until then it survives the private browser restarting; after that the
browser drops it, even in a session that is still running. The site may end the
login sooner. The reply
counts `persistent_cookies` and `session_cookies` (the total is `cookies`) and
gives `session_cookies_expire` (UTC). If neither session store exists, or one
cannot be read (for example a truncated file), the reply's `detail` says so and
the persistent cookies are still copied. A session cookie replaces a persistent
one with the same name, host and path. Private-window cookies are never saved by
Firefox, so they cannot be copied.

Limits: logins held in page storage (`localStorage`) are not copied; the copy
does not follow later logins or logouts in your Firefox (run it again), and a
site that binds a login to its device may still ask again. The session store is
saved every 15 seconds, so a login made just before the import may not be in it
yet. Cookies of a site are its credentials: anyone with the profile can act as
you there.

Some sites keep several accounts signed in at once in one browser (Google,
Microsoft and GitHub, for example). An import copies all of them, and the site's
default account in the session may not be the one the task needs, so the reply
then carries a `warning`. To bring one account only, sign just that account in to
a fresh Firefox profile and import from it:

```sh
MOZ_NO_REMOTE=1 firefox --new-instance --profile /tmp/one-account   # sign in, quit
uv run agent-desktop import-cookies cloud --site google.com --from /tmp/one-account
rm -r /tmp/one-account
```

`--no-remote` alone can open the running Firefox instead. To take a site out of a
profile again, use `forget-site`. It removes the site's cookies and its site storage
(`storage/default`: local storage, IndexedDB, caches), for subdomains too, and
leaves history, bookmarks and the session store alone. The profile must not be
in use:

```sh
uv run agent-desktop forget-site cloud --site google.com
```

To see which logins a profile holds for a site before or instead of removing
them, use `site-cookies` (or `desktop_profiles` with `profile` and `cookies`).
It lists each cookie of the site and its subdomains with its host, name, path,
expiry (a UTC ISO time, or `session`) and `secure` / `http_only` flags, and the
names of the site's storage directories. Values are never shown. It reads a
copy of the database, changes nothing, and is refused while a session uses the
profile (the error names that session). Do not open a profile's `cookies.sqlite`
by hand:

```sh
uv run agent-desktop site-cookies cloud --site google.com
```

`profiles` and a `create` with a profile report the profile's previous session
(`last_session` / `previous_session`): its id and whether it ended `stopped`,
`failed` (with the error) or `recovered`. After a failed or recovered end,
applications may offer to restore a crashed session. If both of that session's
supervisors were killed (`abandoned`), the next `create` on the profile first
stops the old session's processes by token, as `destroy` would, so they cannot
keep writing to the profile. `delete-profile`, `forget-site` and `import-cookies`
do the same.

Each session has private display sockets, D-Bus, configuration and application
profiles. The session supervisor is a child subreaper and starts the private bus
itself, so daemonizing applications and D-Bus-activated services remain in its
process tree and are stopped at teardown. `status` lists those processes. A small
guardian process watches the supervisor; if the supervisor dies, the guardian stops
the session's processes and marks it `failed`. If both are killed, `destroy`
recovers the session using its environment token and the guardian's record of
its process tree. The guardian rewrites that record, `processes.json` in the
session directory, within half a second of the tree changing: each process's
number and start time, with the boot id. Recovery stops the recorded processes
that still run (same number, start time and boot), their descendants, and the
other members of their process groups and Unix sessions, so a child that
cleared its environment, called `setsid` or daemonized is found too. Not found:
a process started in the last half second before both supervisors died, and
one started afterwards whose parent has exited and that shares no process group
or session with a recorded process that still runs.

With `AGENT_DESKTOP_SYSTEMD_SCOPE=1` in the environment of the CLI or MCP
server, `create` starts the supervisors in a transient scope of the user's
systemd manager, `agent-desktop-SESSION.scope` (through `systemd-run --user
--scope`), and the manifest records its cgroup. The kernel keeps every
descendant in that cgroup, so recovery after both supervisors die also stops
processes that cleared their environment or left the process group. It is off
by default (the record above covers most such processes without it) and has
no fallback: without `systemd-run` or a reachable user
manager (which systemd-run finds through `XDG_RUNTIME_DIR`), `create` fails. A
process that moves itself into another unit, for example by running
`systemd-run` itself, leaves the scope. systemd removes the scope once it is
empty.
Screenshots and bounded log tails remain in
`~/.local/state/agent-desktop/SESSION/` after teardown. Set
`AGENT_DESKTOP_STATE_DIR` to choose another state directory. Input reports delivery;
verify its outcome using screenshots or application evidence.

X11 applications run through the private compositor's own Xwayland when labwc
supports it (install `xwayland`); `status` reports its `x_display`. The host's
`DISPLAY` is never passed to applications.

`windows` lists each window's id, title, app_id, states (`activated`, `maximized`,
`minimized`, `fullscreen`) and parent; `focus` activates one by id and returns its
observed window state. It waits up to two seconds for the compositor to report
`activated`, failing if the window closes or activation is not observed. Focus
can change again afterward; this does not prove the application received input.
Each screenshot
returns an `observation` token: a window-topology and focus guard describing the
output and windows (ids, app ids, states, parents; not titles, positions or
pixels). Pass it with `--observation` (CLI) or `observation` (MCP) to input
requests: if a window appeared, closed or changed focus/state, or the output
changed, the request fails with `StaleObservation` and sends nothing. A moved or
resized window, changes inside a window and a change between the check and the
input are not detected; verify outcomes explicitly.

Pointer input uses one persistent wlroots virtual pointer per session with absolute
coordinates in screenshot pixels. Output mode changes are tracked; anything other
than one output at scale 1 is rejected.

Keyboard input uses one persistent virtual keyboard per session with a US layout
on real key codes (Shift for capitals and symbols). Characters a US keyboard lacks
(accents, Greek, CJK) are mapped on demand to spare keys, so any Unicode text can
be typed regardless of layout: up to 10000 characters per request, paced at
about 8 ms per key (`AGENT_DESKTOP_KEY_INTERVAL_MS`). `key` accepts `repeat` (1–100) for repeated presses such as arrow keys. `key` accepts
XKB keysym names (validated with the compositor's libxkbcommon) and ctrl/alt/shift/logo
modifiers (`super`, `meta`, `win` and `cmd` mean `logo`), or chords such as `ctrl+t` or
`ctrl+shift+Tab`. Modifiers are pressed and released as real keys, so release-triggered
shortcuts fire. If the pointer was never moved in a private session, the first
key with Alt puts it in the middle of the desktop: without a pointer in their window, GTK 3
applications open the File menu for any Alt and letter. In a window that the pointer has
not been in, move it there first. On a Hyprland host, keys are placed for its configured layout, because it
matches shortcuts through that layout rather than the sending keyboard's; a `warning` in
the reply says when it could not be read. `key_down` and `key_up` steps in
`desktop_actions` hold a key across steps, for example `Super_L` during `Tab` presses.
Everything held is released when the run ends (after the image, with `screenshot=true`,
so it can show what a held key displays), when a person takes control, and after
30 seconds if the client disappears. While a Hyprland nested inside a private session has
focus (its window is the session's focused toplevel), `type` and `key` place letters for
the layout it reports through `hyprctl -j devices`, read from the instance the session
started, because it reads key codes through its own layout, not the session's.
Characters on that layout's AltGr levels (German `@ € { [ \ ~`, Polish `ą ę ł`) are typed
with a real press of its AltGr key (ISO_Level3_Shift, normally Right Alt), and Shift
where they need it. A `key_down` of such a character is refused; use `key` or `type`. A
`warning` says when that layout could not be read, or that some characters have no key
in it (characters reached only through dead keys or a level-5 key); those are sent as
US keys. Other nested compositors are not detected: give them a US layout. `scroll` takes optional
`x`/`y` (CLI `--x/--y`) to move there first. `delivered` means the input was sent
to the compositor, not that the application handled it: on the host, a
layer-shell panel (quick settings, a launcher) can hold keyboard focus without
appearing in `windows` or the focus fields, so check the result. The private compositor binds only Alt-Tab, Alt-Shift-Tab and Alt-F4; labwc's
default bindings, which execute host commands such as `brightnessctl`, are not loaded.
Applications run as your user, with
host filesystem and network access; graphical separation is not a security sandbox.

## Disk use

Each session keeps its newest 200 screenshots (`AGENT_DESKTOP_KEEP_SCREENSHOTS`);
logs are trimmed per file. Stopped and failed sessions keep their logs and
screenshots until pruned:

```sh
uv run agent-desktop usage                         # sessions by status, bytes, profiles
uv run agent-desktop prune --older-than 7 --dry-run
uv run agent-desktop prune --older-than 7
```

`prune` never removes live sessions or named profiles (`delete-profile` does that).

## Preflight and troubleshooting

```sh
uv run agent-desktop doctor          # tools, runtime directory, wlroots, accessibility
uv run agent-desktop doctor --smoke  # also create, capture and destroy a session
uv run agent-desktop --version       # the installed version; doctor reports it too
```

Each check reports `ok`, `warn` or `fail` with a hint; the command exits 1 on any
failure. When labwc, grim or dbus-daemon is missing, one `hint` at the top links to
the [runtime installation](../runtime/INSTALL.md). It warns when labwc uses a stock wlroots version with the reproduced
X11 mapping race (0.19.3, 0.20.2) and recognises the project's repaired runtime
by the marker `scripts/build_xwayland_runtime.sh` writes beside the library.
It also warns when `firefox` is missing or starts the snap, which only affects
`desktop_browser`.


For the reproduced stock wlroots 0.19.3/0.20.2 X11 mapping failure, see the
optional [project-local runtime repair](../runtime/README.md). If a window does
not appear, inspect `status`, `windows` and `logs` before sending input.

### Experimental Python scripts

With `AGENT_DESKTOP_RUN=1` on the MCP server, `desktop_run(session, code,
timeout=60, screenshot=false)` runs Python against an explicit private session.
Host sessions are refused. The script starts with
`from agent_desktop.script import *`; use `print` for returned text and checks
such as `assert` or `wait` for expected results. For example:

```python
launch(["foot", "--config=/dev/null", "--title=Task terminal", "sh"])
wait(title="Task terminal")
print([window["title"] for window in windows()])
```

A job ends when the script returns, fails, reaches its timeout (1–300 seconds,
counted from when the script starts running, so a loaded machine's interpreter
startup does not use it up), or its MCP call is cancelled. An independent Linux supervisor terminates its
ordinary process group, escalates to SIGKILL after a short grace period, and
reaps its children. Inherited output handles do not extend the call indefinitely.
Ordinary cleanup can add about 1.5 seconds beyond the script deadline;
unresponsive-supervisor recovery has a further bounded grace period. The reply includes
`cleanup.state` (`complete`, `incomplete` or `unknown`) and its scope. Cancellation
waits for cleanup and sends no reply, as required by MCP.

Use `launch(argv, cwd=None)` to deliberately start an application through the
session worker: that application belongs to the desktop and survives script
cancellation. Directly spawning background children ties them to the script job,
including when its main script returns successfully. Descendants that detach
from the process group are outside the cleanup guarantee and can continue.
These lifecycle controls do not sandbox unrestricted Python.

`operations` counts helper calls whose responses returned and lists calls still
in flight or with uncertain delivery. An operation already sent to the desktop
worker may finish after its script has stopped. Check the actual desktop or
output before repeating it. Returned helper calls do not prove that the overall
task succeeded. The journal covers the supplied helpers, not arbitrary Python,
direct calls to `core` or external subprocess effects. Output returns the last
8,000 characters of stdout and stderr; buffered text can be lost on termination.
The supervisor drains output into bounded tails and reports `output_truncated`
for each stream. Temporary output tails and the helper journal are removed when
the job returns. The journal is capped near 1 MiB; `operations.truncated` marks
lost coverage, counts become lower bounds, and delivery remains unknown.

A stopped script supervisor also has a bounded recovery path: the parent verifies
the ordinary group identity before killing it and lets the supervisor reap it.
Unknown cleanup or unavailable output remains explicit; timeout does not imply
that an already-issued application operation was cancelled.

### Offline evidence review (experimental)

Save a run, operation status reply or scoped predicate result as JSON, then create
an offline report:

```sh
uv run agent-desktop review --input evidence.json --output review.html
# A synthetic example with one satisfied, one violated and one unknown check:
uv run agent-desktop review --input docs/examples/evidence-review.json --output review.html
```

For a durable operation, export its status first:

```sh
uv run agent-desktop operation SESSION status --operation-id ID > evidence.json
```

Open the generated HTML locally. Its numbered action timeline keeps delivery
separate from outcome checks (`satisfied`, `violated` or `unknown`), calls out
observation failures and gives recovery advice. Native disclosure controls show
the saved evidence. A returned response never receives a general task-success
label. Missing checks or omitted evidence remain unknown. The report is a view
of saved evidence; it does not perform new checks or replay actions.

The input can contain `steps` with `request`, `dispatch_state`, `result` and
optional `checks`. Checks can also appear at the top level, with `predicate`,
`status`, `scope`, `reason` and `evidence`. A saved predicate result works directly.
Inputs are limited to 2 MiB and generated reports to 4 MiB, with explicit coverage
limits for long or deeply nested evidence. Output replaces the requested file
atomically with mode 0600.

Text/value/equality fields, command arguments, structured file paths, captured
output, secret-like fields, private file URLs and URL credentials/query strings
are redacted by default. Review free-form reasons before sharing: field
redaction cannot identify every private detail. The report contains no JavaScript,
remote assets, external links or action controls. This is a bounded local
experiment; whether it helps people catch failures remains unmeasured.

### Action trace

Each session records its recent actions in `trace.jsonl`: input, launch, focus,
UI actions, screenshots, leases and takeover changes. Each record holds the
controller, the arguments, the focused window before and after, the duration, and
the outcome or error. Typed text and `set_text` values are recorded only as their
length, single-character keys (with or without Shift) as `<character>`, names that are
no key or modifier as `<invalid>` (a password sent as a key by mistake), and launches
as the program name and argument count. A failed `desktop_browser` call keeps only the
kind of error, such as `ValueError: ambiguous`, since the message can quote the page. Input a person sends during takeover is never recorded. The
file is kept under 1 MB and survives `destroy` until `prune`.

```sh
uv run agent-desktop trace SESSION --limit 20
```

Set `AGENT_DESKTOP_TRACE=0` before creating a session to turn it off.

See the [compatibility matrix](COMPATIBILITY.md) for the scope of validation.


Existence-only file waits inspect regular-file metadata and accept binary or
large files without reading their contents. Strict UTF-8 decoding and the 2 MiB
read limit apply when a text or configuration content condition is requested.
