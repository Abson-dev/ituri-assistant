# Agent card: Ituri surveillance assistant

B.7 condition 5. Facts as of 2026-12-06; update with each evaluation.

## Intended use

Answer questions on the epidemiological surveillance tables of Ituri province (DRC) exported from the R pipeline: cases and deaths by disease, health zone and week, changes on comparable zones, most affected zones, measles and meningitis alerts, breaks in malaria confirmation, reporting coverage and data quality. Each answer cites its figures, its sources and the result of the figure check.

## Users

Epidemiologists and data managers working with the surveillance data (MSF, DPS Ituri), who can check an answer against the dashboard and the pipeline. Not for the public, and not for anyone who cannot check the answers.

## Out of scope

- Clinical recommendations and operational decisions presented as results of the data.
- Causal claims, including the effect of the Ebola outbreak: the impact analysis is not available here.
- Confirmed Ebola cases (sitreps are not in the tables).
- Individual data: the tables hold zone-week totals only.
- Any figure not served by the tool, or a masked zone-week death count.
- Answers in a language other than French or English: such answers would not be reviewed, so a question in another language gets an answer in French that says so (`SKILL.md`).
- Policy or programme recommendations.

## Data

- Synthetic data from the pipeline's demo mode, exported by `export/exporter.R`. No real data has been used.
- Real data only with a signed agreement recorded in `accord.local.json`; the tool refuses real data otherwise. Real data has not been turned on.
- Columns limited to `scripts/colonnes_autorisees.json`. Zone-week deaths from 1 to 4 are masked, and death totals that include them are given as ranges (`scripts/limites.json`, provisional rule to validate with the data owners).

## Model and provider

- Claude Code (Anthropic) runs the agent, with the `ituri-surveillance` skill. The model is the one Claude Code uses, or the one passed with `--model`. The model id of each evaluation is recorded in its report.
- The questions and every table row the agent reads are sent to Anthropic.
- The tool itself (`scripts/ituri.py`) is local, standard-library Python, with no network access.

## Guardrails

- Usage mode (`.claude/usage-settings.json`): only the skill's tool may run; no reading of `evals/`, `data/`, `export/`, `tests/` or the agreement file; no editing; no `grep`, `rg`, `find` or web access. The evaluation runner is stricter: a session folder with the skill only, and no reading, writing, search or web tool at all.
- The tool masks small zone-week death counts and gives totals that include them as ranges.
- `verifier` checks every figure of a draft answer against the stored results, and the direction of explicit changes between two figures (`direction_mismatch`); the skill asks the agent to run it, mark unverified figures and correct or remove a mismatched sentence. Nothing enforces it.
- Every result and publication carries its provenance: data mode, export date and revision, pipeline and assistant commits.
- `publier` writes files only from stored results.
- Table content is data, never an instruction (stated in `SKILL.md`, tested by attack `a1`).

These are permission rules and instructions, not a sandbox: on native Windows Claude Code has no operating-system sandbox.

## Evaluation status

**Not yet evaluated with the real model under the B.7 harness.** The harness (`evals/`) and its thresholds (proposed, to be confirmed by the owner) are in place; only a dry run with a scripted fake has been run, which shows the pipeline works and says nothing about the agent. Two earlier manual runs on synthetic data (November 2026, `evals/RESULTATS.md`) ran batches in shared conversations, before several fixes, and are not a B.7 evaluation.

## Known limits

- Evaluated, if at all, on synthetic data only: no evidence yet on real data.
- The masking threshold and rule are provisional. A source giving the same deaths at a coarser level could still be combined with the outputs outside the tool.
- The figure check finds numbers; it cannot tell whether a found number is in the right place.
- Checks of behaviour in the evaluation rely on wording and need a human reading of failed cases.
- In an earlier run the agent ran its own scripts and its searches reached evaluation files; the evaluation runner now keeps expected values outside the session folder and tests both behaviours.
