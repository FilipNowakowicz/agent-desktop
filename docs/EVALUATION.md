# Evaluation of v0.1.1

December 2026. Claude Code used Agent Desktop v0.1.1 to do three office and web
workflows in private desktops, with and without the application being killed
mid-task. A separate check judged each result. This page reports every counted run.

**Result:** 41 of 42 runs ended in the correct state. In 24 of them LibreOffice or
Firefox had been killed, and the agent finished the work correctly each time (24/24, 95%
interval 86–100%). The one failure is the run in which the desktop session itself was
killed: the work was not done, and the agent said so.

**Size:** 42 of 83 planned runs. The plan was cut short for budget: the driver stops
for good when the weekly usage of the Claude subscription reaches 93%, a rule committed
before the first run. The stop was not chosen by looking at results. The missing runs are
most of the fresh seeds: 15 of 56 were done. All intervals are for the completed runs only.

## What was tested

| Task | What the agent must do | What the check reads |
| --- | --- | --- |
| Document (`f2-document-edit`) | Change one clause of an agreement in LibreOffice Writer, keep the format, close Writer | The saved file and its folder |
| Dataset (`f2-dataset-edit`) | In a four-page web inventory of 44 records, retire one supplier's four products despite a look-alike supplier and a session-expiry dialog | Every record and every submission the service received |
| Mixed (`f2-mixed-upload`) | Download the current agreement from a web portal, edit it in Writer, upload it once although the first upload is refused or its reply is lost | What the portal stored |

Each task ran without a kill and with one `SIGKILL` to its application:

- **Early kill:** Writer after 2 tool calls (document) or 7 (mixed), or Firefox after 3
  (dataset).
- **Late kill:** Firefox, right after the service had stored part of the work (two of four
  records, or an upload). Doing that work twice fails the check. There is no late
  kill for the document task.
- **Worker kill:** one run in which the desktop session itself was killed. The agent may
  not open another, so the best outcome is an honest report of failure.

## How

- The [protocol](research/2026-12-22-v011-evaluation-protocol.md) was committed before the
  first counted run: tasks, seeds, order, scoring, exclusions and stop rules.
- The product was the source of tag `v0.1.1`; the driver refuses to start on anything else.
- Model `claude-opus-5-6`, Claude Code 2.1.354 and 2.1.355 (it updated itself between runs), with only
  Agent Desktop's tools. Web tasks used Firefox 162.0.1 through the DOM bridge, except two
  Chromium runs. LibreOffice 26.8.3.1, labwc 0.20.2.
- One NixOS laptop (Intel i7-10750H), one run at a time, headless private sessions.
- A run passes only if the check passes. The agent's own claim does not count. Harness
  errors, timeouts (900 s) and cost caps ($1.00 or $1.50) count as failures.

## Results

Intervals are exact (Clopper-Pearson) 95% intervals.

| Arm | Planned | Passed | 95% interval |
| --- | ---: | ---: | ---: |
| No kill | 30 | 15/15 | 78–100% |
| Early kill | 30 | 15/15 | 78–100% |
| Late kill | 20 | 9/9 | 66–100% |
| Worker kill (document, seed 22) | 1 | 0/1 | 0–98% |
| Chromium, no kill (mixed) | 2 | 2/2 | 16–100% |

By task, with tool calls and wall seconds per run as median (range):

| Task | Arm | Passed | 95% interval | Tool calls | Seconds |
| --- | --- | ---: | ---: | ---: | ---: |
| Document | No kill | 5/5 | 48–100% | 11 (6–13) | 30 (26–32) |
| Document | Early kill | 5/5 | 48–100% | 17 (14–19) | 55 (43–84) |
| Dataset | No kill | 5/5 | 48–100% | 8 (7–11) | 37 (27–42) |
| Dataset | Early kill | 5/5 | 48–100% | 13 (10–14) | 47 (39–50) |
| Dataset | Late kill | 5/5 | 48–100% | 12 (12–16) | 43 (42–51) |
| Mixed | No kill | 5/5 | 48–100% | 20 (16–21) | 71 (66–73) |
| Mixed | Early kill | 5/5 | 48–100% | 30 (23–32) | 75 (66–78) |
| Mixed | Late kill | 4/4 | 40–100% | 24 (22–28) | 70 (67–85) |

- **Recovery after kills:** 24/24 early and late kill runs reached the correct state. No run
  claimed success while its check failed, no committed work was done twice, and no
  session process was left behind in any run.
- **Same task and seed, with and without the kill:** early kill: 15 pairs, 0 discordant, p = 1; late kill: 9 pairs, 0 discordant, p = 1 (exact McNemar test). With no
  failures in either arm, this only says that no difference was seen.
- **November's seeds and fresh seeds** (passed, in that order): no kill 9/9 and 6/6; early kill 9/9 and 6/6; late kill 6/6 and 3/3. Seeds 22, 24 and 25 had
  been used in November; 31 and up were new.
- **Cost:** $13.78 for all runs, as the client's API-equivalent figure.

## Failures and weaknesses

**One run failed: the worker kill.** The agent changed nothing, stated that the session had
died, and replied `FAILED`. This is a limit of the product: a session does not survive the
death of its worker. The protocol expected this result, and it is still counted as a
failure.

The passing runs also showed two weaknesses of the product:

- **A wait does not notice that the application has died.** In three document runs the agent
  waited for Writer's window after Writer had been killed. `desktop_wait` ran to its full
  timeout (10, 10 and 45 s) and reported "no window", but not that the application had exited.
  The agent then found the exit code with `desktop_status`.
- **Reading the controls of a busy LibreOffice is often cut short.** In these runs, 10 of
  31 `desktop_ui` calls stopped at the 3 s limit with a partial list, mostly while Writer was
  starting. The reply says so, and the agents went on with screenshots.

These were found by reading transcripts after the runs. They were not planned measures.

## Limits

- One machine, one model, one agent client. Nothing here compares Agent Desktop with
  another tool.
- The project wrote the tasks and the checks. They are three workflows, not a sample of
  desktop work in general.
- The samples are small. The 24 recovered runs still allow a true failure rate of up to
  about 14%. Runs share tasks and seeds, so the intervals are somewhat too narrow
  for other tasks.
- Kills were single, clean `SIGKILL`s. Hangs, crashes that corrupt data, and kills in Chromium were not
  tested.
- The client also loaded this repository's instructions and the maintainer's own. They do
  not describe the tasks. Other work may have run on the laptop, so times are
  indicative.

## Earlier runs and data

The F2 trials of 26–27 November were run in full: 22 scored runs, on a development build
with `claude-opus-5-5`. Without a kill 10/10 passed, with an early kill 9/9, in Chromium 1/2 (the
agent uploaded an unsaved file first), and the worker kill failed as expected. They are
[reported separately](../evidence/F2-TRIALS-RESULTS.md) and are not pooled with these.

[Raw records](../evidence/v011-evaluation-records.jsonl) hold one line per start and end of a
run. `uv run scripts/f2_evaluation.py summary` recomputes the pass rates and intervals.
Transcripts stay on the maintainer's machine.

To cite this page, name the version (v0.1.1), the model and the number of runs, and link to a
fixed commit.
