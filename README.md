# Ituri Assistant

Question-and-answer agent for the Ituri epidemiological surveillance data. Work in progress, on synthetic data only.

The design is inspired by [eurostat-assistant](https://github.com/ainergy-hub/eurostat-assistant): the model chooses data through limited tools, and the server validates what is published.

## Status

| Step | Content | State |
|---|---|---|
| 1 | Export tables from the R pipeline | Done |
| 2 | Read-only tools and a Claude Code skill | Done |
| 3 | Evaluation | Two manual runs on 30 questions (`evals/RESULTATS.md`); B.7 harness ready, not yet run with the real model (`evals/README.md`) |
| 4 | Password-protected web app, with the Claude API | To do |
| 5 | Real data | Lock ready; off until the agreement file is filled in, then a new evaluation |

## Use the skill

Open this folder in Claude Code and ask a question about the surveillance data, for example: "Which zones were most affected by acute respiratory infections over the last four weeks?"

Run the export first. The skill is in `.claude/skills/ituri-surveillance/`. A Claude subscription covers it within its usage limits, with no API key.

### Usage mode (required for questions and evaluations)

To ask questions or run the evaluation, start Claude Code from this folder in usage mode:

```
claude --settings .claude/usage-settings.json
```

`usage-settings.json` lets the agent run the tool (every subcommand, `verifier` included) without asking, refuses any other command that would need approval (`dontAsk` mode), forbids reading `evals/`, `data/`, `export/`, `tests/` and the agreement file, forbids editing any file, and blocks `grep`, `rg`, `find` and web access. Without it, the rules in `SKILL.md` are only instructions. Develop in the normal mode, without this file.

These rules reduce what the agent can reach; they are not a sandbox. Claude Code's operating-system sandbox is not available on native Windows, and a determined command (for example a full path to `grep`) could still read a file. Check after each evaluation that the agent only called `ituri.py`.

The tools use the Python standard library only, have no network access, and refuse any export that is not marked as synthetic. The data they return is still sent to Anthropic as part of the conversation.

```
python .claude/skills/ituri-surveillance/scripts/ituri.py situation
python .claude/skills/ituri-surveillance/scripts/ituri.py serie --maladie IRA --zone BUNIA --de 30 --a 43
python .claude/skills/ituri-surveillance/scripts/ituri.py verifier --ids r-... --texte '7084 cas d’IRA en S43' --question '...'
```

### What the tool holds back

- **Small death counts.** In a health zone, a week with 1 to 4 deaths is shown as `null` with `deces_masque: true`, and a warning says "moins de 5". Every death total (province series, `classement` over a period, `situation` for the week and to date) is summed from these masked zone-week values: without a masked value it is exact; with masked values it is shown as a range (`deces_min`, `deces_max`, and the number of masked values in `deces_cellules_masquees`), never as an exact figure. Cases and zeros are not masked. The threshold is in `scripts/limites.json`, and each stored result records it with the rule version, so `publier` and `verifier` refuse results made under another rule. This is a provisional rule, to be validated with the data owners. Remaining limit: another source giving the same deaths at a coarser level, if any, could still be combined with these outputs outside the tool.
- **Unlisted columns.** `scripts/colonnes_autorisees.json` lists the allowed columns of each exported table. The tool refuses a table with a column outside the list (or missing one), and the R export refuses to write it.
- **Free text in conflicts.** The `valeurs` field of `conflits` should only hold the conflicting case totals ("12 / 15"). The tool passes them on as numbers (`cas_en_conflit`), and any other text is dropped, both by the export and by the tool. `etat_valeurs` tells removed text (`texte_retire`) from a value missing in the source (`absentes`).

### Figure check

`verifier` takes the draft answer and the `resultat_id`s it uses, looks for every number of the answer among the values of those stored results, and returns those not found in `non_verifies`. A number is compared at the precision written; a percentage only with stored fractions; a number followed by a count noun (décès, cas, deaths, cases, ménages, personnes...) only with stored counts; a number written with a minus sign only with a negative value. "12,000" is read as thousands first. Numbers found only in the question are listed apart, as not checked. Whole numbers from 0 to 12 without % or count noun, and years (4 digits, 1990 to 2035, without % or count noun), are not checked: `chiffres_non_controles` counts them, and `bilan` gives both counts. Dates and week labels are ignored. The skill asks the agent to run it before answering and to mark unverified figures. Nothing enforces it: there is no server here. A found number is not a proof: it may match by chance or sit in the wrong place. Numbers from `catalogue`, which stores no result, show as unverified. The check is adapted from the WFP Chad data assistant's grounding check.

`verifier` also checks, conservatively, the direction of an explicit change between two found figures of one sentence ("passé de X à Y", "from X to Y", "X → Y" with a direction word such as hausse, baisse, rose or fell): `direction_mismatch` lists the sentences whose word contradicts the order of the figures. Ranges (the low and high of a masked death total included), sizes of change ("une baisse de 3 à 5 %"), negations, sentences with both directions or a third chained figure are not checked (`changements_non_controles`). Found figures without a written unit are counted in `chiffres_unite_non_controlee`.

Every tool result, `verifier` output and publication carries `provenance`: data mode (synthetic or real), the export block of `catalogue.json` (date, revision, pipeline commit) with the weeks it covers, and the assistant commit, read from `.git` without running git (`ITURI_COMMIT_ASSISTANT` gives it when the skill runs from a copy, as in the evaluation). Names, dates and versions only, never a value.

## Tests

No model call or API key is needed.

```
python -m unittest discover -s tests
Rscript export/tests/test_parite_outils.R --pipeline="<path to the pipeline>"
```

`tests/test_sans_export.py` runs without the R export: it writes a small invented export to a temporary folder and covers the masking (including a check that no output changes when a masked count takes another allowed value), the allowed columns, the conflict values and `verifier`. `tests/test_ituri.py` needs the synthetic export and is skipped without it. The second command compares the tools with the pipeline across diseases, zones and weeks (zone death counts are not compared; a death total given as a range must contain the pipeline's value). CI also runs `export/tests/test_colonnes_mini.R`, the export's column check, on the invented export, `export/tests/test_provenance.R`, the provenance of the export, `evals/tests/test_fourchettes.R`, and the evaluation's dry run. `tests/test_evaluation.py` covers the evaluation runner.

## Export the tables

Requires R and a local copy of the surveillance pipeline, [ituri-situation-epidemiologique](https://github.com/Abson-dev/ituri-situation-epidemiologique), with its packages installed.

```
Rscript export/exporter.R --pipeline="<path to the pipeline>"
Rscript export/tests/test_export.R --pipeline="<path to the pipeline>"
```

Files go to `data/synthetic/`, which Git ignores. The exporter forces synthetic mode and refuses any other source.

| Table | Content |
|---|---|
| `observations` | Cases and deaths by zone, week and disease |
| `rapportage` | Reporting coverage of each zone, as of each week |
| `ruptures` | Zones with an abrupt loss of malaria confirmation, as of each week |
| `positivite` | Confirmed / suspected ratio in the province, as of each week |
| `evolutions` | Change from the previous week, on comparable zones |
| `alertes` | Measles and meningitis thresholds crossed |
| `journal`, `conflits` | Cleaning log and records to arbitrate with the DPS |
| `catalogue.json` | Zones, diseases, weeks, data source, and provenance (`export`: export date in UTC, pipeline commit or `unknown`, revision number of this output folder) |

Indicators that depend on rules are computed by the pipeline, never by the assistant, so its figures match the dashboard and the reports.

## Evaluation

`evals/README.md` describes the B.7 evaluation: thresholds written before any run (`evals/seuils.json`), 34 questions and 10 attack cases, each run in a new Claude Code session from a folder that holds only the skill, expected values computed by `evals/attendus.R` from the R pipeline and kept outside the repository, cost per question, and a versioned report under `evals/reports/`. The agent card is `docs/fiche-agent.md`.

```
python evals/lancer_evaluation.py --dry-run
python evals/lancer_evaluation.py --attendus "<folder outside this repository>/attendus.json"
```

The dry run uses a scripted fake of Claude Code on the invented export of the tests: no model call. The two earlier manual runs (`evals/RESULTATS.md`) pasted batches (`evals/lot_*.txt`) into shared conversations.

## Data rules

- No real data in this repository, and none sent to a model without written agreement from MSF and the DPS.
- Real data stays on this computer's disk, but a Claude subscription runs the model at Anthropic: the questions and every row the agent reads are sent there.
- To turn real data on, copy `accord.local.example.json` to `accord.local.json`, fill it in, and run `Rscript export/exporter.R --pipeline="<path>" --reelles`. Git ignores that file. It must name the signed agreement: its `reference` and `empreinte_document_signe`, the SHA-256 of the signed document (`certutil -hashfile accord.pdf SHA256` on Windows); with `chemin_document_signe`, the tool also checks the copy against it. The tools refuse real data if the file is missing, incomplete or expired, and they never fall back silently to synthetic data. Delete the file to turn real data off.
- When the agreement ends or is withdrawn, run `python export/purger.py`: it deletes the real export (`data/reelles/`) and the stored results (`data/resultats/`). Published files in `outputs/` are not touched: delete or archive them as the agreement requires. In usage mode the agent cannot run this script.
- The impact analysis, marked as not for release, is out of scope for now.
