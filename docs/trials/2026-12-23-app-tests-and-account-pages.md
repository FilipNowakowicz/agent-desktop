# App tests, account pages and public pages field report, 2026-12-17 to 12-23

This follows the [mail, dashboards and consoles report](2026-12-17-mail-dashboards-and-consoles.md),
whose addendum ended on 12-17 at 15:32 UTC. The data came from
`scripts/usage_review.py --since 2026-12-18` (no calls were made between the addendum
and that day) and `agent-desktop activity`, following the
[usage review workflow](../project/USAGE_REVIEW.md). It found 183 calls in 8
transcripts. `activity` counts 39 sessions and 471 worker operations in the last five
days, against 17 private and 3 host sessions in the transcripts; the others are command-line
sessions, tests and evaluations. Codex transcripts were in the script's search, and none
had a call.

Added to this are the six runs of the
[application-testing trial](../research/2026-12-23-app-testing-protocol.md): 94 calls,
read from their own logs. Names of accounts, sites and institutions are left out. Problems
are described as they stood at `aada5e7`.

## What the work was

| When (UTC) | Project | MCP calls | What the agent did |
| --- | --- | ---: | --- |
| 12-18 01:41 | Life-data tracker | 18 | Previewed versions of a dashboard widget in a private Firefox |
| 12-18, 12-22 | Workstation config | 20 | Tried a keyboard-hint tool on a file manager, and a shell component. Two GPU creates failed |
| 12-21 15:50–15:54 | Writing help | 38 | Read a university's public course pages and saved their text |
| 12-21 17:09–17:16 | Account support | 36 | Asked for a refund in a service's help chat. A bot check stopped the private session, so it went on on the person's own screen |
| 12-21 20:42–20:58 | Credits planning | 47 | Read billing and quota pages of three services with imported logins, one of them on the person's own screen. Compared two builds of an editor |
| 12-21 to 12-22 | Portfolio session | 24 | Registered a package publisher on the person's own screen. Downloaded a data export with an imported login. One GPU create failed |
| 12-23 | Application tests | 94 | Six runs: judged one version of a desktop application each, all six right |

**Testing a desktop application for a bug** is the new kind of use. It is a trial with a
fixed protocol, not a task a person brought.

## Statistics

| | Value |
| --- | ---: |
| Calls in transcripts | 183: `browser` 66, `screenshot` 27, `actions` 20, `create` 17, `destroy` 17, `wait` 9, `launch` 8, `click` 6, `request_human` 4, other 9 |
| Calls in the six runs | 94: `actions` 44, `launch` 11, `wait` 9, `create` 6, `destroy` 6, `ui` 5, other 13. 10 to 36 turns and 0.16 to 1.15 USD a run |
| Tool errors | 9: 5 calls the person cancelled by a mis-click, 3 failed GPU creates, 1 missing executable |
| Batches that stopped early | 9 in transcripts: 4 off-screen, 5 others once each. 4 in the runs, all an unmet window condition |
| Browser waits (`activity`) | 11 fixed, 6 for a condition: 65% fixed, against 40% last time, from few calls |
| Human handoffs | 2 requested, both withdrawn; both tasks then used the person's own screen |
| Placeholder session ids, lost BiDi connections, unknown step keys | 0 (all in the last report) |

## Problems

### Clicks refused as "off-screen" on a page that scrolls smoothly (4 stops, about 15 calls)

An agent wanted to open the sections of a public page. Four batches within a minute
stopped with "off-screen: ... (a visually hidden control)", for elements that `find` had
just listed as visible. It tried other selectors, `view-source:`, the reader view, exported
cookies and coordinates, and got through with a third session, 2400 pixels high.

`click` scrolls to the element and reads its position at once. If the page's CSS has
`scroll-behavior: smooth`, the scroll has only begun by then. A small page with that CSS
gives the same message; the page from the review was not tried again.

### One session list cost 26,000 characters (1 call)

`desktop_status` without a session listed about 190 sessions, all ended. It was the largest
reply of the period and more than a third of the size of all browser replies together.
Records stay until `prune`, so it grows with use.

### GPU sessions fail first on NixOS (3 of 3 creates, again)

Every GPU create in this window and the last one failed, and earlier reports have the same.
The message names the cause and the guide has the commands, but the server's environment
can't be changed by the agent. So each agent built the runtime's Mesa in the shell and
went on with the CLI. One tried four wrong Mesa builds first.

### Bot checks and repeated logins end on the person's screen, by coordinates (3 times)

An imported login did not get past a bot check (2) or a password confirmation (1). Each
time the agent went to the person's own screen. Their Firefox had no BiDi port, so all
43 calls there went by screenshots, window titles and coordinates. The opt-in port
([#254](https://github.com/FilipNowakowicz/agent-desktop/pull/254)) came after two of the
three and was not set up for the third.

### Small costs

- **Alt and a letter opened the wrong menu** in 2 of 6 application runs. Fixed in
  [#291](https://github.com/FilipNowakowicz/agent-desktop/pull/291).
- **Unmet window conditions** (5 in the runs, up to 10 s each): a guess at a window's
  title, a menu item that had moved, a dialog that stayed open, and twice a shortcut that
  opens another dialog in that application. The reply or the screenshot showed what was
  open, and the next call was right.
- **Fixed waits before a screenshot** in `desktop_actions`: 80 of the 120 fixed waits in the
  six runs, which took 70 s together. The screenshot already waits for the screen to settle.
- **`view-source:` and `about:reader`** were tried once each as `open` targets. Both are
  refused, the first with advice.
- **`delete-profile` was not found.** One agent removed a login with `forget-site` and then
  the profile's folder with `rm -rf`. The command exists, but only in the CLI.

## Since the last report

| Last report's problem | Status |
| --- | --- |
| Lost BiDi connection | Did not recur after [#245](https://github.com/FilipNowakowicz/agent-desktop/pull/245) |
| Iframes out of reach | [#253](https://github.com/FilipNowakowicz/agent-desktop/pull/253); no case in this window |
| Ignored step keys, empty scrolls, `selector` with `text` | Did not recur after [#247](https://github.com/FilipNowakowicz/agent-desktop/pull/247) |
| Off-screen elements | **Changed:** the refusal from [#248](https://github.com/FilipNowakowicz/agent-desktop/pull/248) is clear, but was wrong on a smoothly scrolling page |
| Waiting for a handoff without telling the person | Did not recur |
| GPU creates on NixOS | **Unchanged** |

## What this suggests for development

1. **Scroll at once before a click.** Its own pull request, with a test.
2. **List only the newest ended sessions** in `desktop_status`. Its own pull request, with
   a test.
3. **GPU on NixOS** (needs a decision): set the two Mesa variables where the server is
   configured, or add Mesa to the Nix runtime, about 810 MiB more on this machine.
4. **The person's own Firefox** (needs a decision): set up the opt-in port, so that such
   work goes through the page and not by coordinates.

Naming `delete-profile` where agents look, and advice on fixed waits, have too little
evidence so far.
