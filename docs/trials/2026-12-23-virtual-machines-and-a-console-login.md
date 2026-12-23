# Virtual machines and a console login field report, 2026-12-23

This follows the [report of the same morning](2026-12-23-app-tests-and-account-pages.md),
which was merged at 07:19 UTC. The data came from
`scripts/usage_review.py --since 2026-12-23`, following the
[usage review workflow](../project/USAGE_REVIEW.md). It found 61 calls in 2 transcripts, all
after that report, up to 16:49 UTC. `agent-desktop activity` can't be compared with that:
its smallest useful window also holds the application-testing runs and test sessions. Codex
was not in use. Names of accounts, services and systems are left out. It is a small sample,
from one day.

## What the work was

| When (UTC) | Project | MCP calls | What the agent did |
| --- | --- | ---: | --- |
| 07:35–07:39 | Portfolio session | 28 | Changed a DNS setting in a VPN console. The imported login had expired, so it signed in through an imported identity provider login, which the person approved on their phone |
| 16:13–16:48 | Workstation config | 33 | Updated and set up two local virtual machines through a viewer in a private desktop, then opened one on the person's own screen for a step only they should see |

**Operating virtual machines through a viewer** is a new kind of use.

## Statistics

| | Value |
| --- | ---: |
| Calls | 61: `actions` 24, `screenshot` 14, `browser` 11, `launch` 4, `destroy` 4, `create` 3, `request_host` 1 |
| Tool errors | 1: a call the person cancelled by a mis-click |
| Batches that stopped early | 1, an unmet wait on a page that had failed to load |
| Coordinate input | 34 steps, 20 with an observation token |
| Fixed waits | 41 steps, 139 s. The virtual machines account for 33 steps and 120 s |
| Own screen | 1 session, under a minute, closed before the person began |

## What worked

- **The console change took four minutes**, more than two of them waiting for the person's
  phone. `wait` with `gone=true` noticed the approval by itself. The copied logins were
  deleted afterwards with `delete-profile`, which an agent had not found in the last report.
- **The handover to the person's screen was clean.** The agent destroyed its private desktop
  first, so nothing of its own could see the machine, opened one window on their screen,
  checked its title and disconnected.

## Problems

### A page that failed to load is waited for until the timeout (1 case, 30 s)

`start` with a url met a DNS failure. It returned `settled: false` after 10 s, the `wait`
after it stopped unmet after 20 s, and neither named the failure. The only sign was the title
"Problem loading page".

Reproduced on `3217b9f` (0.2.2 and later fixes) with a host name that doesn't exist: `start` 10 s, `wait` 20 s, both
unsettled, and `text` returned an empty string as if the page were blank. `open` is better.
It fails with `NS_ERROR_UNKNOWN_HOST`, but calls the delivery uncertain.
The cause: Firefox's error page never reports itself as fully loaded, so `settle` waits for it
until the time is up. The page's internal address does hold the reason.

### A viewer window hides the machine inside it (about half of the 33 calls)

To the desktop, a virtual machine is one window. There are no controls to list, and an
observation token does not cover what changes inside it. In this work:

- a first click only gave the viewer focus, and the command typed next went to the
  machine's desktop instead of its terminal;
- `Alt+F4` closed the viewer, not the program in the machine; the viewer asked first;
- a click without a token hit the viewer's close button; it asked first here too;
- no condition could be waited for, hence 120 s of fixed waits.

After a few rounds the agent sent keys and took pictures through the hypervisor's own
command line: about 20 shell commands each, with a small script it wrote for typing. That
also worked at the boot menu, and for both machines at once. For a virtual machine it was
the better route, and the desktop was mostly useful for clicks.

### Small costs

- **Fixed waits after a click** in the browser (4 steps, 11 s). The reply's hint about `wait`
  without seconds was followed in the next call, but not later.
- **Adding a second site's login** meant closing the browser and creating the session again.
  That is by design: `import-cookies` needs the profile to be free. Importing both sites at
  the start avoids it.

## Since the last report

| Last report's problem | Status |
| --- | --- |
| Clicks refused as off-screen on smoothly scrolling pages | Fixed in [#301](https://github.com/FilipNowakowicz/agent-desktop/pull/301); no case in this window. The full test run later found a click lost there after typing, fixed for 0.2.3 |
| Session list of 26,000 characters | Fixed in [#302](https://github.com/FilipNowakowicz/agent-desktop/pull/302); not called |
| GPU creates on NixOS | No case |
| Bot checks and repeated logins end on the person's screen | One repeated login, approved by phone, stayed in the private session |

## What this suggests for development

1. **Report a failed page load at once.** `start`, `wait` and `text` should say that the page
   did not load, and why where Firefox tells. Its own pull request, with a test.
2. **A short note on virtual machines** in the usage guide: click once for focus, expect
   window shortcuts to reach the viewer, and prefer the hypervisor's own keys and
   screenshots. Documentation only.

A session type that drives a virtual machine directly is already listed in the
[big directions](../research/2026-11-10-big-directions-wip.md). One use is not enough
evidence to start on it.

**Follow-up, the same day:** both are done and in 0.2.3.
