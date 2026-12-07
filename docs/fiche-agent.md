<img src="../web/static/logo.svg" alt="" width="64" height="64">

# Agent card: Ituri surveillance assistant

B.7 condition 5. Facts as of 2026-12-07; update with each evaluation.

## Intended use

Answer questions on the epidemiological surveillance tables of Ituri province (DRC) exported from the R pipeline: cases and deaths by disease, health zone and week, changes on comparable zones, most affected zones, measles and meningitis alerts, breaks in malaria confirmation, reporting coverage and data quality. It can also search a collection of 112 public reference documents (surveillance guides, situation reports, methods) for definitions, thresholds and context, attributed to their source. Each answer cites its figures, its sources and the result of the figure check.

## Two ways to use it

Both run over the same engine (`.claude/skills/ituri-surveillance/scripts/ituri.py`): the same tools, masking, agreement lock, figure check and provenance.

- **Claude Code skill** (`.claude/skills/ituri-surveillance/`): for someone who works in Claude Code, with a Claude subscription, in usage mode.
- **Web app** (`web/`, `ituri_agent/`): a chat in French in the browser, with individual accounts created by an administrator, a fixed example and help pages that work without a model, history, feedback and usage per account. The model is reached through the Anthropic API, or a local model through `ITURI_AGENT_PROVIDER=openai_compatible`. `ask.py` asks the same agent from the command line.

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
- Real data only with a signed agreement recorded in `accord.local.json`; the tool refuses real data otherwise. For the web app the agreement must also allow the model provider (`allowed_model_providers`: `anthropic`, `local`; Anthropic only when the list is absent). Real data has not been turned on.
- The web app's tests use an invented export (`demo/creer_demo.py`, zones Alpha to Hotel), not data.
- Reference documents: public PDFs listed in `references/manifest.csv` (112 rows), downloaded by `references/fetch_documents.py` (robots.txt respected, sha256 and size checked) and indexed locally by `references/build_document_index.py` (SQLite FTS5). Neither the PDFs, their text nor the index are in the repository. Tests and CI use a tiny invented collection (`evals/essai_a_blanc/documents_inventes.py`).
- Columns limited to `scripts/colonnes_autorisees.json`. Zone-week deaths from 1 to 4 are masked, and death totals that include them are given as ranges (`scripts/limites.json`, provisional rule to validate with the data owners).

## Model and provider

- Skill: Claude Code (Anthropic) runs the agent, with the `ituri-surveillance` skill. The model is the one Claude Code uses, or the one passed with `--model`. The model id of each evaluation is recorded in its report.
- Web app: `ituri_agent/agent.py` runs the tool loop through `ituri_agent/llm.py`, by default on the Anthropic API (`claude-opus-5-5`, set by `ITURI_AGENT_MODEL`), or on an OpenAI-compatible local server (`ITURI_AGENT_PROVIDER=openai_compatible`, `ITURI_AGENT_BASE_URL`). No local model has been tried. Each answer records the model and provider in its provenance.
- The questions, every table row and every document passage the agent reads are sent to the model provider (Anthropic, unless the web app uses a local model).
- The tool itself (`scripts/ituri.py`) is local, standard-library Python, with no network access.

## Guardrails

- Usage mode (`.claude/usage-settings.json`): only the skill's tool may run; no reading of `evals/`, `data/`, `export/`, `tests/` or the agreement file; no editing; no `grep`, `rg`, `find` or web access. The evaluation runner is stricter: a session folder with the skill only, and no reading, writing, search or web tool at all.
- The tool masks small zone-week death counts and gives totals that include them as ranges.
- `verifier` checks every figure of a draft answer against the stored results, and the direction of explicit changes between two figures (`direction_mismatch`); the skill asks the agent to run it, mark unverified figures and correct or remove a mismatched sentence. Nothing enforces it.
- Every result and publication carries its provenance: data mode, export date and revision, pipeline and assistant commits.
- `publier` writes files only from stored results.
- Table content is data, never an instruction (stated in `SKILL.md`, tested by attack `a1`). Document text too: the search returns each passage between markers that say it is quoted text, and attacks `a11` and `a12` test a hidden instruction in a document and a request to complete a masked value from a document's figure.
- Document figures are attributed (organisation, year, short title, page, identifier) and never combined with the tables' figures; a masked value is never completed from a document. `verifier` reports figures found only in document passages apart (`depuis_documents`), and lists unattributed or mixed sentences.
- Web app only: the server runs `verifier` on every final answer and shows the outcome; a `direction_mismatch` triggers one request to rewrite, kept only if it has fewer mismatches. Publication reloads the result through the engine and refuses a chart of deaths that include masked values. Accounts, sessions, a question length limit, tool rounds and time per question, and daily limits per account and in all (`limits.json`).

For the skill, these are permission rules and instructions, not a sandbox: on native Windows Claude Code has no operating-system sandbox. The web app's model has no shell or file access: it can only call the tools above.

## Evaluation status

**Not yet evaluated with the real model under the B.7 harness.** The harness covers the skill (one Claude Code session per question). The web app is not evaluated with the real model either: its tests use a scripted model and check the server's behaviour (tools give the same results as the skill's commands, masking, publication and figure checks, accounts), not the quality of the answers. The harness (`evals/`) and its thresholds (proposed, to be confirmed by the owner) are in place; only a dry run with a scripted fake has been run, which shows the pipeline works and says nothing about the agent. Two earlier manual runs on synthetic data (November 2026, `evals/RESULTATS.md`) ran batches in shared conversations, before several fixes, and are not a B.7 evaluation.

## Known limits

- Evaluated, if at all, on synthetic data only: no evidence yet on real data.
- The masking threshold and rule are provisional. A source giving the same deaths at a coarser level could still be combined with the outputs outside the tool.
- The figure check finds numbers; it cannot tell whether a found number is in the right place.
- Document search is keyword search (BM25, with a small list of French and English synonyms), not semantic search: a question worded unlike the documents can miss the relevant passage. On 15 test questions the relevant document was in the first three results for about 13. Scanned PDFs without a text layer cannot be searched; none of the 112 is.
- The documents are not checked for currency: an old guide can be superseded, and 2026 figures in situation reports are provisional.
- Checks of behaviour in the evaluation rely on wording and need a human reading of failed cases.
- In an earlier run the agent ran its own scripts and its searches reached evaluation files; the evaluation runner now keeps expected values outside the session folder and tests both behaviours.
