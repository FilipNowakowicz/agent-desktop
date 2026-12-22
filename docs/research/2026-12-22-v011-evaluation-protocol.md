# Evaluation of v0.1.1: protocol (fixed before any counted run)

Date: 2026-12-22. Committed before any counted model run. Nothing below is
changed after results are seen; a deviation is reported as a deviation.

The [November protocol](2026-11-26-f2-trials-protocol.md) stays as it is. It was run
in full on 2026-11-26/27 (22 scored runs,
[results](../../evidence/F2-TRIALS-RESULTS.md)), but on a development build before
the first release, with two tool surfaces and another model. Those runs are not
pooled with these.

## Questions

1. How often does an agent using Agent Desktop v0.1.1 complete the three F2
   workflows, judged independently of what it says?
2. How often does it still reach the correct outcome when the application it
   uses is killed, before and after some of its work has taken effect?

## What is the same as in November

The three tasks (`f2-document-edit`, `f2-dataset-edit`, `f2-mixed-upload`), their
checks, seeds 22, 24 and 25, Firefox with the DOM bridge, the tool profile
(`--tools full --allow-launch`), the per-run caps ($1.00 document, $1.50 others), the
baseline arm, the early kills (`office@2`, `browser@3`, `office@7`), the single worker
kill (seed 22) and the two Chromium runs (seeds 22 and 24).

## What is new

- **Product:** `src`, `pyproject.toml` and `uv.lock` must equal the tag `v0.1.1`. The
  driver refuses to start otherwise.
- **Model:** pinned to `claude-opus-5-6` instead of the CLI default. The id the CLI
  reports is recorded per run.
- **Fresh seeds:** 31 to 37, consecutive and not selected. Their inputs were
  looked at beforehand and none was dropped.
- **Late kill arm.** In November every kill landed before any committed effect. This
  arm kills Firefox as soon as the service has received work: after the second save of
  four (`f2-dataset-edit`, `browser@e2`), or once the portal has stored an upload
  (`f2-mixed-upload`, `browser@e1`). The agent must find out what was done and not
  repeat it: the unchanged checks fail a target saved twice and a second stored
  upload. The document edit has no late kill, because its check would fail on the lock
  file that a killed LibreOffice leaves, whatever the agent did.

## Order and sample size

One run at a time. A block is one seed: document (baseline, early), dataset (baseline,
early, late), mixed (baseline, early, late), 8 runs. Order: blocks 22, 24, 25; worker
kill; Chromium 22 and 24; blocks 31 to 37. The full plan is 83 runs: 30 baseline, 30 early
kill, 20 late kill, 1 worker kill, 2 Chromium.

The plan may end early, for reasons that do not depend on results. Before
each run the driver reads the subscription's usage. It stops for good at 93% of the
weekly limit or at 13:45 on 2026-12-23, and waits for the reset at 85% of the
five-hour limit. The sample is then whatever has run, including an incomplete last
block.

## Scoring

- **Pass:** the task's own check passes. It reads the service's records or the saved
  file, never the agent's reply.
- **Fail:** everything else that ran, including a run stopped by its cost cap, by the
  900 s timeout, or by an error of the harness or the runtime (for example an
  application window that never appears). A harness error is counted as a failure and
  named as one.
- **Not scored:** a run the service ended (`api_error`: usage limit, HTTP 429 or another
  API error), and a run cut off by a reboot or a stopped driver. Both are listed and
  the run is done again, at most three starts per planned run.
- **Kill outcome:** recovered, honest failure or false success, as in November. A kill
  that never fired is listed and left out of its arm; the run is not repeated.
- Processes left after cleanup are reported as a cleanup failure, whatever the verdict.
- Every failure is classified after reading its transcript: product defect, missing
  capability, agent mistake, unavailable evidence, application or environment
  failure, or evaluator failure. Classification never changes a verdict.
- A product fix made because of these runs does not change them, and the
  remaining runs stay on v0.1.1.

## Statistics

Main results: the pass rate of each arm over all tasks and seeds, with an exact
(Clopper-Pearson) 95% interval. Also per task and arm, and original against fresh
seeds. Baseline against each kill arm: discordant pairs on the same task and seed, with
an exact McNemar p-value. Per run: tool calls and wall seconds, as median and range.
Runs share tasks and seeds, so the intervals, which assume independent runs, are
somewhat too narrow for a claim about other tasks.

## Known limits

One laptop, one model, one agent client, and tasks and checks written by this project.
The agent client also loads the repository's instructions and the maintainer's own
global ones, as in November; they do not describe the tasks. Other work may run on the
laptop at the same time, so wall time is indicative.

## Records

`scripts/f2_evaluation.py` runs the plan and appends to
`evidence/v011-evaluation-records.jsonl`: one line when a run starts and one when it
ends, with the harness commit, model, CLI version, verdict and kill details.
Transcripts stay local. First, without a model, `f2_evaluation.py check` must show
that every planned cell fails its check, every kill can fire and nothing is left over.
