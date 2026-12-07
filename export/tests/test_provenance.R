# Tests the provenance written by the export in catalogue.json (export/tables.R): export date, pipeline commit read
# from the .git files, revision number. Needs base R and jsonlite only: no pipeline and no data, so CI runs it.
#   Rscript export/tests/test_provenance.R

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
ecrire <- function(chemin, ...) {
  dir.create(dirname(chemin), recursive = TRUE, showWarnings = FALSE)
  writeLines(c(...), chemin)
}

temp <- tempfile("provenance")
dir.create(temp)
a <- strrep("a", 40)
b <- strrep("b", 40)

# A repository on a branch, then with packed refs, then with a detached HEAD.
depot <- file.path(temp, "depot")
ecrire(file.path(depot, ".git", "HEAD"), "ref: refs/heads/main")
ecrire(file.path(depot, ".git", "refs", "heads", "main"), a)
verifier(identical(commit_git(depot), a), "commit of the branch")
unlink(file.path(depot, ".git", "refs", "heads", "main"))
ecrire(file.path(depot, ".git", "packed-refs"), "# pack-refs with: peeled", paste(b, "refs/heads/main"))
verifier(identical(commit_git(depot), b), "commit from packed refs")
ecrire(file.path(depot, ".git", "HEAD"), a)
verifier(identical(commit_git(depot), a), "detached HEAD")

# A git worktree: .git is a file pointing to .git/worktrees/<name>, whose commondir points back to .git.
meta <- file.path(depot, ".git", "worktrees", "wt")
ecrire(file.path(meta, "HEAD"), "ref: refs/heads/main")
ecrire(file.path(meta, "commondir"), "../..")
wt <- file.path(temp, "wt")
ecrire(file.path(wt, ".git"), paste("gitdir:", normalizePath(meta, winslash = "/")))
verifier(identical(commit_git(wt), b), "commit of a worktree")

# Not a repository, or a branch that cannot be read.
verifier(identical(commit_git(file.path(temp, "rien")), "unknown"), "no folder")
dir.create(file.path(temp, "sans_git"))
verifier(identical(commit_git(file.path(temp, "sans_git")), "unknown"), "no .git")
ecrire(file.path(temp, "casse", ".git", "HEAD"), "ref: refs/heads/absente")
verifier(identical(commit_git(file.path(temp, "casse")), "unknown"), "unreadable branch")

# This repository gives its own commit when it is a git checkout.
if (file.exists(file.path(racine, ".git"))) verifier(grepl("^[0-9a-f]{40}$", commit_git(racine)), "commit of this repository")

# Revision: 1 without a previous catalogue, then one more than the previous one; an invalid value restarts at 1.
catalogue <- file.path(temp, "sortie", "catalogue.json")
verifier(identical(revision_suivante(catalogue), 1L), "first revision")
dir.create(dirname(catalogue))
jsonlite::write_json(list(synthetique = TRUE, export = list(revision = 4L)), catalogue, auto_unbox = TRUE)
verifier(identical(revision_suivante(catalogue), 5L), "next revision")
jsonlite::write_json(list(synthetique = TRUE), catalogue, auto_unbox = TRUE)
verifier(identical(revision_suivante(catalogue), 1L), "catalogue without provenance")
writeLines("{ broken", catalogue)
verifier(identical(revision_suivante(catalogue), 1L), "unreadable catalogue")

# The block written in catalogue.json: UTC date, commit, revision, and nothing else.
p <- provenance_export(depot, file.path(temp, "nulle_part", "catalogue.json"), as.POSIXct("2026-01-19 09:30:00", tz = "UTC"))
verifier(identical(p, list(date = "2026-01-19T09:30:00Z", commit_pipeline = a, revision = 1L)), "provenance block")
verifier(identical(names(jsonlite::fromJSON(jsonlite::toJSON(p, auto_unbox = TRUE))), c("date", "commit_pipeline", "revision")),
         "provenance as JSON")

# The exporter writes it in the catalogue.
exporteur <- readLines(file.path(dirname(ici), "exporter.R"), warn = FALSE)
verifier(any(grepl("export = provenance_export(pipeline, file.path(sortie, \"catalogue.json\"))", exporteur, fixed = TRUE)),
         "exporter.R writes the provenance in catalogue.json")

unlink(temp, recursive = TRUE)
if (echecs > 0L) quit(status = 1)
cat("R provenance check passed.\n")
