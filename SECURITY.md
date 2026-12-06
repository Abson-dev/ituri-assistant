# Security

## Reporting a problem

Please report a vulnerability, or any surveillance data you find in this repository, privately through [GitHub's private vulnerability reporting](https://github.com/Abson-dev/ituri-assistant/security/advisories/new), not in a public issue. If a report concerns exposed data, it will also be raised with the data owners.

## What the design protects

- **Real data stays off.** The tool and the R export refuse real data unless a complete, unexpired agreement file is recorded locally (`accord.local.json`, ignored by Git). Without it, only synthetic data is used, and the tool never falls back to it silently.
- **The agreement is traceable.** The record names the signed agreement by its reference and the SHA-256 of the signed document; `python export/purger.py` deletes the real export and stored results when it ends.
- **No data in the repository.** Exports, results and the agreement file are ignored by Git.
- **A limited tool.** `ituri.py` uses the Python standard library only, opens no network connection and does not write to the data folder.
- **Allowed columns only.** The tool refuses a table with a column outside `colonnes_autorisees.json`, and the R export refuses to write one. The free-text `valeurs` field of `conflits` is passed on only as numbers.
- **Small death counts masked (provisional).** Zone-week deaths below the threshold in `limites.json` (currently 1 to 4) are replaced by `null` in the tool outputs. Every death total the tool serves (province, period, ranking, overview to date) is summed from these masked values, never from raw values: a total that includes masked values is given only as a range, with the number of masked values it includes. Each stored result records the rule version and the threshold; results made under another rule or threshold are refused. This rule is provisional, pending validation with the data owners.

## What it does not protect

- **Tool results leave the computer.** They are sent to Anthropic as part of the Claude Code conversation. Agree this with the data owners before any real data.
- **The agent is not sandboxed.** In the normal mode, Claude Code keeps shell and file access, and the rules in `SKILL.md` are only instructions. The usage mode (`claude --settings .claude/usage-settings.json`, see the README) adds permission rules: tool only, no reading of `evals/`, `data/`, `export/`, `tests/` or the agreement file, no edits. They reduce what the agent can reach but are not an operating-system sandbox.
- **Masking has limits.** Cases are not masked. The masking applies to the tool outputs: the exported tables in `data/` keep every value, so an agent outside the usage mode could read them directly. Another source that gives the same deaths at a coarser level (a report or a dashboard, if any) could still be combined with the tool's outputs outside the tool.
- **Answers can be wrong.** The `verifier` command checks the answer's figures against the stored results, but the agent runs it because `SKILL.md` asks, not because anything enforces it, and a number can be found by chance. Check the sources under each answer.
