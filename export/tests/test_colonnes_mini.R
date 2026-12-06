# Runs the export's column check (export/tables.R) on the small invented export of tests/test_sans_export.py.
# Needs base R and jsonlite only: no pipeline and no data, so CI runs it.
#   python -c "import sys; sys.path.insert(0, 'tests'); from pathlib import Path; import test_sans_export as t; t.ecrire_mini_export(Path(sys.argv[1]))" <folder>
#   Rscript export/tests/test_colonnes_mini.R <folder>

args <- commandArgs(trailingOnly = TRUE)
if (length(args) != 1 || !dir.exists(args[1])) stop("Pass the folder of the invented export.", call. = FALSE)
dossier <- args[1]
ici <- normalizePath(dirname(sub("^--file=", "", grep("^--file=", commandArgs(FALSE), value = TRUE)[1])), winslash = "/")
racine <- dirname(dirname(ici))
source(file.path(dirname(ici), "tables.R"), encoding = "UTF-8")

echecs <- 0L
verifier <- function(condition, message) {
  if (!isTRUE(condition)) {
    echecs <<- echecs + 1L
    cat("FAIL:", message, "\n")
  }
}
refus <- function(expr, motif) {
  tryCatch({ force(expr); FALSE }, error = function(e) grepl(motif, conditionMessage(e), fixed = TRUE))
}

autorisees <- lire_colonnes_autorisees(file.path(racine, ".claude/skills/ituri-surveillance/scripts/colonnes_autorisees.json"))
catalogue <- jsonlite::read_json(file.path(dossier, "catalogue.json"), simplifyVector = TRUE)
verifier(setequal(names(autorisees), catalogue$tables), "same tables as the catalogue")

for (nom in names(autorisees)) {
  x <- utils::read.csv(file.path(dossier, paste0(nom, ".csv")), check.names = FALSE, colClasses = "character")
  verifier(!refus(verifier_colonnes(x, nom, autorisees), ""), paste(nom, "accepted"))
  avec_nom <- x
  avec_nom[["nom_patient"]] <- rep("x", nrow(x))
  verifier(refus(verifier_colonnes(avec_nom, nom, autorisees), "outside the allowed list"), paste(nom, "extra column refused"))
  verifier(refus(verifier_colonnes(x[-1], nom, autorisees), "lacks allowed columns"), paste(nom, "missing column refused"))
}
verifier(refus(verifier_colonnes(data.frame(zs = "A"), "autre_table", autorisees), "not in colonnes_autorisees.json"),
         "unknown table refused")

v <- utils::read.csv(file.path(dossier, "conflits.csv"), colClasses = "character")$valeurs
verifier(identical(valeurs_sures(v), v), "numeric conflict values kept")
verifier(identical(valeurs_sures(c("12 / 15", "3 / NA", "M. X, 34 ans", "", NA)), c("12 / 15", "3 / NA", "texte_retire", NA, NA)),
         "free text removed, missing value kept missing")

if (echecs > 0L) quit(status = 1)
cat("R column check passed on the invented export.\n")
