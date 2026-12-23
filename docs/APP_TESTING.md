# Test a desktop app

Two ways to check that something in a desktop application works, both in a private
desktop that does not touch your screen:

- **Ask an agent**, for a question you have once or a bug report you want to confirm.
- **Run a script in CI**, for a behaviour you want checked on every change. No model.

You need Agent Desktop and its runtime ([installation](../README.md#installation)).
Applications run as your user with access to your files: this is not a sandbox. Give the
agent copies of files that matter.

## Ask an agent

With the MCP server connected, one line is enough if it names the behaviour, the command
and the form of the answer:

> Check whether Replace All in the editor replaces every match above the cursor when the
> direction is Up and Wrap around is off, using samples/fruit.py. Start it with ./myapp in
> a private desktop. Put WORKS or BROKEN on the first line of your answer, then say what
> you saw.

- **Name one behaviour.** "Does the app work?" was not tested.
- **Supply the input that matters**, such as a file with an unusual name.
- **Read the reason, not only the verdict.** It says what was tried and what was not.

### What was measured

On 2026-12-23, `claude-opus-5-6` got requests like this one, with only the Agent Desktop
tools. Each of three applications was tested once in a version with a known bug and once
in the version that fixed it. The agent was not told that there were two versions. The
[protocol](research/2026-12-23-app-testing-protocol.md) was written first, and no run was
repeated.

| Run | App | Request | Version | Verdict | Right | Needed help | Tool calls | Time | Cost |
| ---: | --- | --- | --- | --- | --- | --- | ---: | ---: | ---: |
| 1 | Mousepad (GTK 3) | Preferences can be used with the keyboard alone | 0.6.4 (fixed) | WORKS | yes | no | 35 | 212 s | 1.15 USD |
| 2 | FeatherPad (Qt 6) | The Recently Modified menu shows file names correctly | 1.6.3 (fixed) | WORKS | yes | no | 18 | 94 s | 0.28 USD |
| 3 | FeatherPad (Qt 6) | The Recently Modified menu shows file names correctly | 1.6.2 (broken) | BROKEN | yes | no | 9 | 71 s | 0.16 USD |
| 4 | Mousepad (GTK 3) | Preferences can be used with the keyboard alone | 0.6.3 (broken) | BROKEN | yes | no | 14 | 91 s | 0.38 USD |
| 5 | IDLE (Tk, X11) | Replace All upwards replaces every match above the cursor | 3.14.6 (broken) | BROKEN | yes | no | 9 | 47 s | 0.18 USD |
| 6 | IDLE (Tk, X11) | Replace All upwards replaces every match above the cursor | 3.14.7 (fixed) | WORKS | yes | no | 9 | 43 s | 0.18 USD |

Six of six verdicts were right, and the reasons given matched the known bugs. The runs cost 2.33 USD
together and took 43 to 212 seconds each. Run 1 cost the most because the agent went through
every page of the Preferences window.

This is a small test. Each request pointed at the behaviour that was broken in one of the
versions, so it shows that an agent can confirm or rule out a named bug, not that it finds
unknown ones. It covers one model, three applications and one run per version.
Cost is the client's own estimate. The answers are in
[`evidence/app-testing-records.jsonl`](../evidence/app-testing-records.jsonl).

One thing got in the way: in Mousepad, Alt+E and Alt+S opened the File menu instead of
Edit and Search. Both Mousepad agents met this and used F10 and the arrow keys. It is not a
bug in Mousepad: in 0.2.0, GTK 3 applications do this until the pointer has been in their
window. With 0.2.0, move the pointer over the window first. Later versions do it at the
first Alt key.

## Check it in CI

Once you know the steps, a script can repeat them without a model. The example in
[`examples/app-check/`](examples/app-check/) checks the IDLE behaviour above:

- [`check.sh`](examples/app-check/check.sh) starts the application, sends keys, saves the
  file and counts the replacements. It exits 0 or 1 and keeps two screenshots.
- [`workflow.yml`](examples/app-check/workflow.yml) installs Agent Desktop on GitHub's
  Ubuntu 24.04 runner, runs the script and uploads the screenshots.

To adapt it:

1. Start your application instead of IDLE, and wait for its window title.
2. Prefer keys and element names to coordinates, which change with fonts and window sizes.
3. Decide the result from something exact: a saved file, a window title or
   `agent-desktop wait --element`. Keep screenshots for people to look at.
4. Run it once on a version you know is broken. A check that has never failed proves little.

On 2026-12-23 this workflow ran on GitHub with both Python versions: it failed on 3.14.6
("Replaced 1 of 8") and passed on 3.14.7 ("Replaced 8 of 8"), in under a minute each
([run](https://github.com/FilipNowakowicz/agent-desktop/actions/runs/51199444681)). That copy
differed only in its trigger, the list of versions and the artifact names.

Running an agent inside CI was not tested. It would need a model key in the repository's
secrets and costs money on each run.
