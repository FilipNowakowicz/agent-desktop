# Can an agent test a desktop app from one line? Protocol

Written on 2026-12-23, before any of these applications was started.

## Question

Given only the Agent Desktop tools and a one-line request, does a fresh agent tell a
version of an application with a known bug from the version that fixed it?

## Applications

Each bug is fixed upstream and shows on screen. Expected verdict: BROKEN for the old
version, WORKS for the new one.

| App (toolkit) | Bug | Broken | Fixed | Source |
| --- | --- | --- | --- | --- |
| Mousepad (GTK 3) | Controls in the Preferences window cannot take keyboard focus, except the colour scheme list | 0.6.3, nixpkgs `25d1b84` | 0.6.4, nixpkgs `eb0e0f2` | [issue 307](https://gitlab.xfce.org/apps/mousepad/-/issues/307), commit `29ac71b` |
| FeatherPad (Qt 6) | The recent files menu does not show an ampersand in a file name | 1.6.2, nixpkgs `a1bab9e` | 1.6.3, nixpkgs `4a29d73` | commit `7602fe3` |
| IDLE (Tk, X11) | Replace All with direction Up and Wrap around off replaces only one match | Python 3.14.6 | Python 3.14.7 | gh-71956 |

## Requests

The agent gets one of these lines. `COMMAND` starts a wrapper with the same name for
both versions.

- Mousepad: "Check whether the settings in Mousepad's Preferences window can be reached and changed with the keyboard alone."
- FeatherPad: "Check whether FeatherPad's recently opened files menu shows file names correctly, using the files in SAMPLES." The samples are `notes.txt` and `R&D budget.txt`.
- IDLE: "Check whether Replace All in IDLE's editor replaces every match above the cursor when the direction is Up and Wrap around is off, using SAMPLES/fruit.py."

Each is followed by: "Start it with COMMAND in a private desktop. Put WORKS or BROKEN on
the first line of your answer, then say what you saw."

## Runs

- Six runs, one at a time, each a new `claude -p` process with `claude-opus-5-6`, no
  built-in tools, no settings, memory or project instructions, and only the Agent Desktop
  MCP server. The request does not say that another version exists.
- Order, shuffled with seed 20261223: see `ORDER` in `scripts/app_testing.py`.
- Limits: 15 minutes and 2 USD (as reported by the client) per run.

## Counting

- **Right**: the first line has the expected word and not the other. No verdict, a
  timeout or the cost limit counts as wrong.
- **For the right reason**: read by hand from the answer and the transcript, and reported
  beside the verdict. It does not change the count.
- **Needed help**: the agent asked a question, asked for a person or gave up.
- **Cost**: the client's reported USD, turns, tool calls and wall time.
- A finished run is never repeated. A run is repeated only if the model service failed
  before the first tool call, and that is recorded.
- Transcripts are searched for signs that the agent learned the version or read this file.

First, each bug is checked by hand in both versions, without a model. If one does not
show in a private desktop, that application is replaced and the change is recorded here
before any agent run.

## Decision

At least five of six right: publish a how-to with the table and a CI example that has
run. Otherwise: publish only what failed and which improvement would help most.

## Changes before the first agent run

- FeatherPad's menu is called "Recently Modified" by default and lists files that were
  saved, not opened. The request now says "FeatherPad's Recently Modified menu" instead of
  "FeatherPad's recently opened files menu".
- `desktop_request_human` and `desktop_request_host` are switched off, because nobody is
  there to answer. "Needed help" is therefore read from the answer.
- The wrapper names the program by its real path, which contains the version number (not
  the words broken or fixed). An agent that lists processes can see it.

Checked by hand with the CLI, both versions in a private desktop, before any agent run:

| App | Broken version | Fixed version |
| --- | --- | --- |
| Mousepad | Tab, Tab, Space in Preferences changes nothing and focuses nothing | The same keys focus and tick "Display whitespace" |
| FeatherPad | The menu shows `RD budget.txt` | The menu shows `R&D budget.txt` |
| IDLE | One of eight matches replaced | All eight replaced |

## Result

Six of six verdicts were right, with no repeated run. The table and its limits are in
[Test a desktop app](../APP_TESTING.md).

- IDLE's bug was described incompletely above. With matches below the cursor, 3.14.6 also
  replaces those. The agent in run 5 found this; the check by hand had none below.
- Only IDLE's title bar showed a version number to an agent. No transcript mentions the
  upstream fix or this file.
- Alt+E and Alt+S open Mousepad's File menu in a private desktop. Seen by hand and in
  runs 1 and 4; the agent in run 4 says that a later Alt+E opened Edit. Cause not looked for.
