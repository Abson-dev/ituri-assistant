# Changelog

## Unreleased

### Added

- `verifier` command: checks every number of a draft answer against the stored results it cites and returns the unverified ones; numbers found only in the question are listed apart, as not checked. Adapted from the WFP Chad data assistant's grounding check. `SKILL.md` asks the agent to run it before answering and to mark unverified figures. The usage-mode rule for `ituri.py` already covers it.
- `scripts/colonnes_autorisees.json`: the allowed columns of each exported table. The tool refuses a table with a column outside the list or missing one; the R export checks every table before writing.
- `scripts/limites.json`: the threshold for small death counts (provisional, to be validated with the data owners).
- `tests/test_sans_export.py`: tests that run without the R export, on a small invented export written to a temporary folder, so CI runs them.

### Changed

- Death totals no longer reveal masked zone counts: every death total (province series, `classement` over a period, `situation` for the week and to date) is summed from the masked zone-week values, and a total that includes masked values is given as a range (`_min`, `_max`, `_cellules_masquees`). Stored results record the masking rule version and threshold; `publier` and `verifier` refuse results made under another rule. A threshold of 2 is refused. `SKILL.md` reads the threshold from the results instead of hard-coding it.
- Stricter figure check in `verifier`: decimals before letters and scale suffixes, thousands groups, "12,000" read as thousands first, percentages compared only with fractions and counts only with counts, signs, small numbers and years checked when followed by % or a count noun. The output counts the numbers not checked (`chiffres_non_controles`, `bilan`).
- `qualite` tells removed conflict text (`etat_valeurs: texte_retire`, written by the R export) from a missing value (`absentes`).
- CI runs the R column check of the export on the invented export.
- Zone-level death counts from 1 to 4 (`serie --zone`, `classement`) are replaced by `null` with `deces_masque: true` and a warning ("moins de 5"). Cases, zeros and province totals are unchanged. Secondary masking is not handled.
- `qualite` no longer passes the free-text `valeurs` field of `conflits`: it returns `cas_en_conflit`, the conflicting case totals as numbers, or `null` with a warning when the field holds anything else. The R export also blanks a non-numeric `valeurs`.
