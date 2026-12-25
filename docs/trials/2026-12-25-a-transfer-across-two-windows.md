# A transfer across two windows field report, 2026-12-25

This follows the [report of 2026-12-23](2026-12-23-virtual-machines-and-a-console-login.md),
which ended at 16:49 UTC that day. The data came from
`scripts/usage_review.py --since 2026-12-23` (106 calls in 3 transcripts), following the
[usage review workflow](../project/USAGE_REVIEW.md), and from the sessions' own action traces.
61 of the calls were in the last report and 6 were that review's own check of a bug. The other
39 are one use, on one day, so this is a small sample. Codex was not in use. Names of services,
applications and accounts, and all amounts, are left out.

## What the work was

| When (UTC) | Project | MCP calls | What the agent did |
| --- | --- | ---: | --- |
| 14:19–14:54 | Workstation config | 39 | A guided transfer between a web account and an application inside a virtual machine, side by side on the person's own screen. The agent filled in forms and compared both sides; the person gave the go-ahead and did the final step |

It combines two earlier uses, acting on the person's screen and operating a virtual machine
through a viewer. The browser was the person's own, without a DOM connection, and the machine
is one window to the desktop. So everything went by coordinates and pictures.

## Statistics

| | Value |
| --- | ---: |
| Calls | 39: `actions` 27, `screenshot` 5, `request_host` 3, `destroy` 3, `launch` 1 |
| Tool errors | 0 |
| Runs that stopped early | 3: a `wait` over the limit, the person's own input, an unknown window id |
| Coordinate input | 36 steps, 17 with an observation token |
| Fixed waits | 54 steps, 229 s, against 1 wait for a condition |
| Pictures | 22 of the whole screen, 9 of a region |
| Settling | 25 of 26 settled pictures took the full 3 s, about 80 s together |
| Own screen | 3 sessions, 10 minutes together |

## What worked

- **Short host sessions.** The agent closed its session while the person took over, and asked
  again when there was more to do.
- **The person's input stopped the agent.** A run after they had used the computer was refused
  before its first step.
- **Pictures of a region at twice the size** were enough to compare most values.

## Problems

### Keys arrived in the machine as other keys (3 rounds)

A typed shell line lost every Shift (`:` became `;`, `>` became `.`), which left the shell
waiting for a closing quote. `ctrl+c` did not get it out, nor did holding `ctrl` with
`key_down`. The agent used the hypervisor's own keys instead.

There are two separate causes. A viewer passes key codes on to the machine and drops the rest:

1. `type` sent shifted characters with a modifier mask only, without pressing Shift. `key`
   did the same for a single capital.
2. On a Hyprland host, `key` puts a shortcut on the position it has in the *host's* layout, so
   that the compositor's shortcuts match. This host uses Dvorak, where `c` is on the US `i`
   key. The machine, with a US layout, got `ctrl+i`, which is Tab.

Reproduced on 0.2.3 with a throwaway machine that prints each character it gets, in
`remote-viewer`, first in a private desktop and then in a nested Dvorak Hyprland standing in for
the person's screen. `echo "A: b>c" & (d)` arrived as `echo 'a; b.c' 7 9d0`, and `ctrl+c` as
Tab, both as a chord and with the key held.

### A still picture on a screen that never is

Every picture after input waits until the screen is still, at most 3 s. On this screen that
nearly always took the full 3 s, also for a picture of one region, because a change anywhere
counted.

### A run stopped halfway over a value known at the start (1 case)

The fifth step was a `wait` of 35 s, over the limit of 30. It was refused only when its turn
came, after a command had been typed and started.

### A window on another workspace (1 case)

The agent took a window's address from `hyprctl` and got "Unknown window". `desktop_windows`
lists windows on other workspaces, and `focus` brings the workspace up (checked in the nested
Hyprland), but the error said neither.

### Small costs

- The refusal after the person's input spoke of "that screenshot", to a call that had passed
  no token.
- A picture right after typing lacked the last four characters, because the viewer lagged. It
  looked like a typing error.
- Small text in the machine could not be read from a picture of the screen, enlarged or not.
  The agent took the hypervisor's screenshot twice.
- One click on a tab in the machine did nothing and worked when repeated. Not reproduced; the
  cause is unknown.

## Since the last report

| Last report's problem | Status |
| --- | --- |
| A failed page load is waited for | Fixed in 0.2.3; no case |
| A viewer window hides the machine inside it | Unchanged: 229 s of fixed waits, no conditions. The keys that did not arrive are a cause the last report did not see |
| The first click only gives the viewer focus | Not seen; the guide now says so |
| Agents move to the hypervisor's keys and screenshots | Back, this time for a defect that can be fixed |

## What this suggests for development

1. **Press real keys for a viewer.** A real Shift for typed text, and US positions for
   shortcuts while a viewer has focus.
2. **Let a region settle by itself**, and tell agents to end with one on a busy screen.
3. **Check every `wait` before a run starts**, and say in the two refusals above what to do.
4. **Notes in the guide** on lag and small text in a viewer.

Not proposed for building yet:

- **Ending the wait early on a busy screen.** `screenshot=true` could stop waiting once only
  the same area keeps changing. That risks a picture of a half-loaded page, so it needs a
  measurement first.
- **A wait for text in a picture**, or a session type for virtual machines. Two uses in three
  days make the second more plausible; it stays in the
  [big directions](../research/2026-11-10-big-directions-wip.md).

**Follow-up, the same day:** 1 and 4 are in [#317](https://github.com/FilipNowakowicz/agent-desktop/pull/317), 3 in [#318](https://github.com/FilipNowakowicz/agent-desktop/pull/318) and 2 in
[#319](https://github.com/FilipNowakowicz/agent-desktop/pull/319). The keys were tried with `remote-viewer` only, not with the machine and
viewer of this use.
