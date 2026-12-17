# Mail, dashboard previews and web consoles field report, 2026-11-25 to 12-17

This follows the [exchange research and lecture fetch report](2026-11-25-exchange-research-and-lecture-fetch.md),
which covered use through 2026-11-25. The new uses in this window come from a
personal finance and life-data tracker. Its agents read the person's university
webmail through an imported login, changed mail rules and filters in two mail
accounts, and set up an OAuth client in a cloud console. They also opened the
tracker's own HTML dashboard in a private Firefox about twenty times to check
design changes for the person. The workstation-configuration project used Agent
Desktop for cloud storage and backup consoles, a monitoring service, a GitHub
token and shell tests. The lecture-notes and flashcard projects fetched captions,
files and course listings as before. A research project used the person's own
screen once to create an account and fill in a form.

The data came from `scripts/usage_review.py --since 2026-11-25` and
`agent-desktop activity --days 22`, following the [usage review workflow](../project/USAGE_REVIEW.md).
The script found 776 calls in 25 transcripts. 6 calls in one `/lecture` transcript
from 11-25 03:24 were already covered by the previous report. 3 calls in three
transcripts were scripted checks of the host prompt made while #225 was developed.
This report covers the other 767 calls in 21 transcripts. Account names, mail
addresses, course and institution names, project identifiers and cookie values are
left out. This is a dated record, and problems are described as they stood at
`74fcbd1`.

## What the work was

| When (UTC) | Project | MCP calls | What the agent did |
| --- | --- | ---: | --- |
| 11-26 04:41–06:44 | Workstation config | 78 | Imported logins from the person's Firefox for four sites. Created a backup bucket key and sent it to a file. Created a storage account in a cloud portal, mostly by coordinates because the portal's form is in an iframe. Approved a CLI device login, approved a cloud-drive OAuth consent, and exported a video site's cookies for a long download job |
| 11-26 05:13–05:15 | Workstation config | 22 | Tested a notification-centre fix in a guarded private desktop: started the shell, sent notifications, clicked each dismiss button |
| 11-27 23:43–11-28 04:38 | Workstation config | 57 | Read and later deleted a GitHub fine-grained token. Set up channels and checks in a monitoring service, pasting a secret topic URL through the session clipboard |
| 11-28 00:46–04:01 | Workstation config | 5 | A GPU session failed, as on NixOS before. Tested a battery-warning change in a CPU session |
| 11-28 05:49 | Workstation config | 3 | Drove a terminal emulator's remote control in a throwaway desktop |
| 11-28, 12-07, 12-08, 12-11 | Lecture notes | 66 | `/lecture` runs: captions and course files, API listings through "Raw Data", cookies exported for a recording download |
| 11-29, 12-04, 12-11, 12-14 | Flashcards | 36 | Synced course modules and files. Re-imported an expired login twice. Checked maths rendering in a local preview page |
| 11-29 22:10–23:33 | Job search | 28 | Read a public internship tracker and nine firms' job pages, saved tables to files |
| 12-04 07:47–09:31 | Workstation config | 19 | Two GPU creates failed. In a CPU session, paired and started a game-streaming client against the laptop's own streaming server to test it |
| 12-07 16:58–20:28 | Life-data tracker | 183 | Imported the university mail login, searched for gym confirmations and saved the result list in seven scrolled sections. Then 19 short sessions to preview the tracker's HTML dashboard: hover tooltips, drags on a timeline, phone layout |
| 12-07 21:33–21:49 | Life-data tracker | 72 | Set up a cloud project's OAuth consent screen and client for the tracker's Gmail importer, and authorised it. Signed one saved login out by mistake on the way |
| 12-08 18:56–19:16 | Life-data tracker | 72 | Created a mail forwarding rule in the university webmail and a matching filter in the main mail account; previewed a map fix |
| 12-14 22:03–22:07 | Research | 56 | On the person's own screen: signed up to a forecasting site with "Continue with Google", created a bot account, saved its API key without reading it, filled in a data-request form |
| 12-17 14:48–14:59 | Life-data tracker | 70 | Deleted the forwarding rule and filter, which didn't work. Looked at what an automation portal and a data-export page allow. Exported a gym booking site's cookies for a shell scraper |

Two kinds of use are new. **Reading the person's own mail** was the fallback after
the mail provider's own connector was blocked by the university. The person
said so and asked for this route. **Previewing a dashboard while it's designed**
takes a private Firefox for each round of feedback, with hovers and drags by
coordinates and cropped screenshots. Each round was a fresh session of 4 to 12 calls.

## Statistics

| | Value |
| --- | ---: |
| MCP calls (new uses) | 767: `desktop_browser` 326, `actions` 144, `screenshot` 99, `create` 69, `destroy` 67, `launch` 22, `click` 20, `profiles` 8, `move` 5, other 7 |
| Private sessions | 66 created in transcripts, 1 host session. `activity` reports 81 sessions (80 headless, 1 host) and 1,092 worker operations. The other 15 sessions have no transcript in this window |
| Profiles | Learning platform 32 uses, main mail account 16, university mail 13, monitoring 9, GitHub 4, cloud console 4, and video, backup and cloud-storage profiles 2 each |
| Browser batches | 108. 17 stopped early: 7 unmet waits, 3 ambiguous matches, 2 missing elements, 2 uncertain (a lost BiDi connection and an off-screen element), 3 others |
| Waits in browser batches | 44 fixed and 65 for a condition: 40% fixed, down from 76%. `open` now waits for the page to settle ([#226](https://github.com/FilipNowakowicz/agent-desktop/pull/226)) |
| Screenshots | 220 in `activity`: 141 scaled, 50 cropped |
| Input | 357 input operations, 299 with an observation token. Most coordinate input was hovers and drags on the dashboard, the cloud portal's iframe form and the host session |
| Tool errors | 20, plus 17 batch stops. Each is covered below |
| Human handoffs | 2 login requests, both in one conversation. One was withdrawn, and the person never did the other. Both logins came from an import instead |
| Account changes | A bucket key, a storage account, an OAuth client and consent screen, a mail rule and filter (later removed), a deleted GitHub token, monitoring channels, a new site account and a form submission. Each was asked for by the person |

## What worked

- **Imported logins are the default route.** `import-cookies` was run 10 times
  for 7 profiles, by the agent itself after the person agreed. When a login had
  expired (learning platform twice, main mail account once), the agent re-imported
  it and carried on in the next call.
- **Secrets stayed out of the conversation.** A backup key and the OAuth client
  secret went to 0600 files with `send` (selector and clipboard sources), and a
  storage token through `send source="clipboard"`. On the host screen, the agent
  cropped screenshots away from an API key, copied it with the site's button and wrote
  the host clipboard to a file from the shell. It never read the key.
- **Fewer fixed waits.** 40% of browser waits were fixed pauses, against 76% last
  time. After `open`, agents mostly read the page at once.
- **Bot checks on the host.** On the person's screen, the agent waited for the
  window title "Just a moment" to go, and went on in under a second.
- **Short lecture runs.** Caption fetches still take 4 to 6 calls. A run that saved
  into a missing folder fixed the path in its next call.
- **Named covers, again.** A loading screen and a cookie banner were reported by name.
  Each time the agent handled them in its next call: it waited for the loading
  screen to go, or clicked "Accept".
- **Stale observations caught the person's own input.** On the host screen, the
  person clicked while the agent worked. Two coordinate clicks were refused with
  `StaleObservation` and nothing was sent. The agent took a new screenshot and
  carried on.

## Problems

### A lost BiDi connection can't be reconnected (3 times)

On 11-26, 11-27 and 12-17, a `desktop_browser` call failed with `sent 1011 (internal
error) keepalive ping timeout`. The next call failed with `session not created:
Maximum number of active sessions`, and every later browser call failed the same way.
Twice the agent destroyed the session and created a new one. Once, in a cloud
portal, it went on by keyboard and coordinates.

The cause is in `browser.Browser`. `websockets.sync.client.connect` pings every 20 s
by default and drops the connection when Firefox doesn't answer within 20 s, which
happens while a heavy page keeps Firefox busy. `browser_request` then sets
`self.browser = None`. `attach_browser` finds Firefox still running and opens a new
socket, but Firefox still holds the old BiDi session and allows only one, so
`session.new` is refused. The session's browser stays unusable until Firefox restarts.

This is the most costly problem in this window. The error doesn't say what to do,
and the only way out is to lose the session's tabs.

### `find` can't see into iframes

A cloud portal renders its create forms in iframes. `find` and `wait` return
nothing there, so the agent switched to screenshots and coordinates for about 40
calls. A misplaced click typed one field into another. The tool text doesn't say
that iframes are out of reach.

### A `scroll` step with `direction` and `amount` does nothing

The agent wrote `{"action": "scroll", "direction": "up", "amount": 30}` twice. The
step takes `dx` and `dy`. Both default to 0, so the step "succeeded" without scrolling.
The agent noticed ("Scrolling didn't move the page") and used the keyboard. Unknown step
keys are ignored, and a scroll of 0 notches isn't refused.

### `selector` and `text` together ignore the text

`click` with `selector: "#views button"` and `text: "Everywhere"` stopped with
"6 elements match '#views button'". When `selector` is given, `FIND` doesn't look
at `text`. Agents expect the two to narrow each other, and the message gives no
hint that the text was dropped.

### The agent waited for a login handoff without telling the person

On 12-07, the agent called `desktop_request_human` and then `desktop_control` with
`wait_seconds: 600` in the same turn. The client moved the wait to the background, and
the person saw no take command. Eight minutes later they asked "what do I need to run?".
Then they asked why the agent hadn't imported their Firefox login. The server
instructions say to suggest an import first, and to give the person the take command
before waiting. Neither was followed. A minute later the import worked.

Earlier in the same conversation, the agent clicked "Sign out" in a cloud console's
account menu by mistake. It was trying to switch accounts in a saved profile, and that
profile's login was lost.

### An off-screen element gave an unclear "uncertain" stop

In a mail filter dialog, a `click` on a checkbox stopped with `move target out of
bounds: Move target (-4871, 133)`, marked uncertain. The input is visually hidden
far off-screen, and its label is what takes the click. `visible()` accepts it,
because it has client rects. The agent fell back to coordinates.

### Saving into a missing folder

`download` and `save` refuse a `to_file` whose folder doesn't exist (4 errors in two
runs). Each agent recovered at once, but each time it cost a call.

### Small costs

- **Placeholder session ids.** Twice on 12-17 and once on 11-27, the agent called
  `desktop_browser` with `session: "placeholder"` or `"pending"` in parallel with
  `desktop_create`. The error was clear, and it recovered in the next call. This was
  also in the last report.
- **A first scroll after a move.** In the webmail's message list, a `scroll` with `x`
  and `y` moved the pointer but didn't scroll. A separate move, a 1 s wait, then the
  scroll worked. This happened once, so it's a lead to test, not a confirmed bug.
- **`wait` over 30 s.** A batch with `wait seconds: 40` stopped at the limit, and the
  agent split it.
- **The browser `key` step.** It doesn't exist, and the refusal sent the agent to
  `desktop_key`. The agent searched through the URL instead.
- **GPU sessions on NixOS.** All 3 GPU creates failed with the runtime message, as
  in earlier reports. The agent built Mesa by hand once and used a CPU session the
  other times.
- **Many short sessions for one design.** The dashboard previews created and destroyed
  19 sessions in 3.5 hours. Each takes a few seconds, so this is cheap. Keeping one
  session and reloading the page would have served as well.
- **Profile internals.** On 11-28, a `/lecture` run used the project's own script to
  read the profile's cookie store directly. Later runs used `send source="cookies"`
  instead. There were no hand edits of cookie files.

## Since the last report

| Last report's suggestion | Status |
| --- | --- |
| Keep a handoff's login through the restart | **Fixed** ([#230](https://github.com/FilipNowakowicz/agent-desktop/pull/230)). No handoff completed in this window, so it wasn't exercised |
| Recognise challenge pages | **Fixed** ([#235](https://github.com/FilipNowakowicz/agent-desktop/pull/235)). Used on the host, through a window-title wait |
| Say where relative files go | **Fixed** ([#224](https://github.com/FilipNowakowicz/agent-desktop/pull/224)). Every `save`, `send` and `download` this time used an absolute path |
| `within` page-script error | **Fixed** ([#224](https://github.com/FilipNowakowicz/agent-desktop/pull/224)). It didn't recur after 11-25 |
| PDFs Firefox displays | **Fixed** ([#232](https://github.com/FilipNowakowicz/agent-desktop/pull/232)). No PDF viewer case came up |
| Long-lived cookie exports | **Decided** ([#236](https://github.com/FilipNowakowicz/agent-desktop/pull/236)): allowed for long jobs. Used for a video download, the lecture runs and a scraper, all in scratch or runtime folders |
| Placeholder session id | **Back**: 3 times |
| Prefer importing a login to a handoff | **Back**: see above |
| Tool surface review | Done in [#240](https://github.com/FilipNowakowicz/agent-desktop/pull/240). Of the 17 default tools, only `desktop_ui` wasn't called |

## Addendum: 12-17 15:00–15:32

The same tracker transcript went on after this review's data was collected, for 103
more calls. The agent set a data-export service's scheduled export in a private
session with the imported login, using DOM clicks on the service's checkboxes. Then
the export needed the password again. The agent asked for a handoff, and the person
asked why the login from their own Firefox couldn't be used. The service asks for the
password again before an export, even in a signed-in browser. The agent didn't say
so. The person released control, the agent tried once more, and then it finished the
export on the person's own screen.

- **The BiDi drop came back twice.** One drop came right after a 13-minute wait while
  the person had control. Each was followed by "Maximum number of active sessions"
  on the next call. Same cause as suggestion 1, on the server still running `main`.
- **Keys went to a keyboard extension.** The person's Firefox had no BiDi port, so
  the host work was by coordinates. To find options on a long page, the agent pressed
  `ctrl+f`, typed the option's name, then pressed `Return` and `Escape`, eight times.
  That Firefox runs Tridactyl. There, `ctrl+f` scrolls, and letters typed outside a
  text field are its commands. The person reported unexpected keybinds. Nothing in
  the host reply told the agent about the extension (suggestion 9).

## What this suggests for development

1. **Recover the browser after a lost BiDi connection.** Turn off the client's
   keepalive (`ping_interval=None`; every command has its own timeout). When
   `session.new` is refused with "Maximum number of active sessions", restart the
   session's own Firefox, as `restore_bridge` already does. Otherwise, say in the
   error that destroying and recreating the session is the way out. Add a test that
   closes the socket under a running Firefox and checks that the next call works.
2. **Reject unknown step keys and empty scrolls.** In `desktop_actions` and browser
   `steps`, refuse keys a step doesn't take, naming the right ones (`dx`/`dy`).
   Refuse a scroll of 0 notches.
3. **Combine `selector` and `text`.** When both are given, keep the selector's matches
   whose text or label matches. Say so in the tool text.
4. **Click a hidden input through its label.** When the element's centre is
   outside the viewport after scrolling, click its `<label>` if it has one.
   Otherwise refuse before any input, with "off-screen (visually hidden) element".
5. **Make handoffs visible.** In the `desktop_request_human` reply and the
   `desktop_control` text, say: end your turn with the take command and the reason
   now, and wait only after the person answers. The person can't see tool results,
   and a long wait may run in the background. Also repeat the "suggest an import
   first" line in the `desktop_request_human` description itself.
6. **Iframes** (needs a design). Either let `find`, `click` and `fill` reach
   same-origin and cross-origin frames through BiDi's per-frame browsing contexts,
   or say in the tool text that frame content needs `desktop_ui` or coordinates.
7. **Create missing folders** (needs a decision). Let `save` and `download` create a
   missing parent folder under the person's home or the agent's scratch folder,
   or keep the refusal and name the folder to create.
8. **Clipboard `send` on the host** (needs a decision). `send source="clipboard"`
   is refused in host sessions, so the agent read the host clipboard from the
   shell. Allowing it during an approved host session would keep that path
   inside the tool and return only a digest.
9. **Warn about keyboard extensions on the host.** When the person's default
   Firefox profile has an active Tridactyl, Vimium, Vim Vixen or Surfingkeys, say so
   in the host reply. Tell the agent to type only into a field it clicked and to avoid
   page shortcuts.

## Follow-up

Each suggestion went into its own pull request, all based on `main` and independent
of each other.

| Suggestion | Where |
| --- | --- |
| 1. BiDi recovery | [#245](https://github.com/FilipNowakowicz/agent-desktop/pull/245) |
| 2–3. Step keys, empty scrolls, `selector` with `text` | [#247](https://github.com/FilipNowakowicz/agent-desktop/pull/247) |
| 4–5. Hidden inputs through their label; visible handoffs | [#248](https://github.com/FilipNowakowicz/agent-desktop/pull/248) |
| 6. Iframes | Documented as out of reach in [#250](https://github.com/FilipNowakowicz/agent-desktop/pull/250); reaching them is [#246](https://github.com/FilipNowakowicz/agent-desktop/issues/246) |
| 7. Missing folders | [#250](https://github.com/FilipNowakowicz/agent-desktop/pull/250): created only under a folder of the user's that no one else can write to, at most 3 levels, without `..` |
| 8. Clipboard `send` on the host | Not merged. [#251](https://github.com/FilipNowakowicz/agent-desktop/pull/251) allowed it only right after the agent's own copy, before the person's next input. A second review showed that a changed digest can't tell the agent's copy from the person's, so the private-session-only rule stays |
| 9. Keyboard extensions on the host | [#249](https://github.com/FilipNowakowicz/agent-desktop/pull/249) |
