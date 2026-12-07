# Table builders shared by the exporter and its tests.

# Real data needs the agreement recorded by the user on this computer. Same rules as the Python tool.
verifier_accord <- function(chemin) {
  refus <- function(m) stop("Refused: ", m, " See accord.local.example.json.", call. = FALSE)
  if (!file.exists(chemin)) refus("no agreement file on this computer.")
  a <- jsonlite::read_json(chemin)
  if (!is.character(a$accorde_par) || !nzchar(trimws(a$accorde_par))) refus("accorde_par is empty.")
  if (!is.character(a$reference) || !nzchar(trimws(a$reference))) refus("reference is empty: number or title of the signed agreement.")
  if (!is.character(a$empreinte_document_signe) || !grepl("^[0-9a-fA-F]{64}$", trimws(a$empreinte_document_signe)))
    refus("empreinte_document_signe must be the SHA-256 of the signed document.")
  # The Python tool also checks the signed copy against this SHA-256; base R has no SHA-256.
  copie <- trimws(a$chemin_document_signe %||% "")
  if (nzchar(copie) && !file.exists(copie)) refus("the signed document is not at chemin_document_signe.")
  lire_date <- function(x) tryCatch(as.Date(x, format = "%Y-%m-%d"), error = function(e) as.Date(NA))
  debut <- lire_date(a$date_accord)
  fin <- lire_date(a$echeance)
  if (is.na(debut) || is.na(fin)) refus("date_accord and echeance must be valid dates.")
  if (debut > Sys.Date()) refus("the agreement date is in the future.")
  if (fin < Sys.Date()) refus("the agreement has expired: delete the real data with python export/purger.py.")
  if (!isTRUE(a$couvre_envoi_a_anthropic_avec_abonnement)) refus("the agreement does not cover sending data to Anthropic with a subscription.")
  if (!isTRUE(a$reglage_entrainement_desactive)) refus("the model training setting is not confirmed as off.")
  if (length(a$personnes_autorisees) == 0) refus("personnes_autorisees is empty.")
  if (!identical(trimws(a$exclusions %||% ""), "")) refus("exclusions are not implemented yet: the tables would hold excluded data.")
  a
}

# Provenance of an export, written in catalogue.json: dates, versions and a revision number only, never a value.
# The commit checked out in a folder is read from its .git files, without running git (same rule as the Python
# tool): "unknown" if the folder is not a git repository or the commit cannot be read.
commit_git <- function(dossier) {
  lire <- function(f) {
    if (!file.exists(f) || dir.exists(f)) return("")
    x <- readLines(f, n = 1L, warn = FALSE)
    if (length(x)) trimws(x[1]) else ""
  }
  hache <- function(x) grepl("^[0-9a-f]{40}$", x)
  tryCatch({
    git <- file.path(dossier, ".git")
    if (!dir.exists(git)) {
      ligne <- lire(git)
      if (!startsWith(ligne, "gitdir:")) return("unknown")
      chemin <- trimws(sub("^gitdir:", "", ligne))
      git <- if (grepl("^([A-Za-z]:)?[/\\\\]", chemin)) chemin else file.path(dossier, chemin)
    }
    tete <- lire(file.path(git, "HEAD"))
    if (hache(tete)) return(tete)
    if (!startsWith(tete, "ref:")) return("unknown")
    ref <- trimws(sub("^ref:", "", tete))
    commun <- if (nzchar(lire(file.path(git, "commondir")))) file.path(git, lire(file.path(git, "commondir"))) else git
    for (base in unique(c(git, commun))) {
      x <- lire(file.path(base, ref))
      if (nzchar(x)) return(if (hache(x)) x else "unknown")
    }
    emballees <- file.path(commun, "packed-refs")
    if (file.exists(emballees)) {
      l <- readLines(emballees, warn = FALSE)
      l <- l[endsWith(l, paste0(" ", ref))]
      if (length(l) && hache(sub(" .*$", "", l[1]))) return(sub(" .*$", "", l[1]))
    }
    "unknown"
  }, error = function(e) "unknown")
}

# One more than the revision of the catalogue already in the output folder, or 1.
revision_suivante <- function(chemin_catalogue) {
  ancienne <- tryCatch(jsonlite::read_json(chemin_catalogue)$export$revision, error = function(e) NULL, warning = function(w) NULL)
  if (is.numeric(ancienne) && length(ancienne) == 1L && !is.na(ancienne) && ancienne >= 1) as.integer(ancienne) + 1L else 1L
}

provenance_export <- function(pipeline, chemin_catalogue, maintenant = Sys.time()) {
  list(date = format(maintenant, "%Y-%m-%dT%H:%M:%SZ", tz = "UTC"),
       commit_pipeline = commit_git(pipeline),
       revision = revision_suivante(chemin_catalogue))
}

# Allowed columns of each exported table, shared with the Python tool (which refuses any other column).
lire_colonnes_autorisees <- function(chemin) {
  x <- jsonlite::read_json(chemin, simplifyVector = TRUE)
  x[!startsWith(names(x), "_")]
}

verifier_colonnes <- function(x, nom, autorisees) {
  if (!nom %in% names(autorisees)) stop("Refused: table ", nom, " is not in colonnes_autorisees.json.", call. = FALSE)
  hors <- setdiff(names(x), autorisees[[nom]])
  manquantes <- setdiff(autorisees[[nom]], names(x))
  if (length(hors)) stop("Refused: table ", nom, " has columns outside the allowed list: ", paste(hors, collapse = ", "), call. = FALSE)
  if (length(manquantes)) stop("Table ", nom, " lacks allowed columns: ", paste(manquantes, collapse = ", "), call. = FALSE)
  invisible(x)
}

# The conflicting case totals ("12 / 15"). Any other text in this free-text field could carry details on a
# person, so it is not exported: "texte_retire" instead. A missing value (NA or empty) stays missing, written as an
# empty field, so the tool can tell removed text from a value the source never had.
valeurs_sures <- function(x) {
  nombre <- "(-?[0-9]+([.][0-9]+)?|NA)"
  ok <- grepl(paste0("^\\s*", nombre, "(\\s*/\\s*", nombre, ")*\\s*$"), x)
  absent <- is.na(x) | !nzchar(trimws(x))
  ifelse(absent, NA_character_, ifelse(ok, x, "texte_retire"))
}

# Zones that reported both weeks AND have a line for this disease in both weeks. A zone in a
# malaria confirmation break reports, but has no confirmed line, so it does not feed the change.
zones_comparables_avec_ligne <- function(d, code, s) {
  rapportees <- function(x) unique(d$zs[d$semaine == x])
  communes <- intersect(rapportees(s), rapportees(s - 1L))
  ligne <- function(x) d$zs[d$maladie == code & d$semaine == x]
  length(Reduce(intersect, list(communes, ligne(s), ligne(s - 1L))))
}

construire_alertes <- function(d, s, cfg) {
  dd <- d[d$semaine <= s, ]
  dplyr::bind_rows(
    alertes_rougeole(dd, s, cfg) |> dplyr::transmute(zs, maladie = "ROUGEOLE", statut = "alerte", cas = cas_S, taux_100k = NA_real_),
    alertes_meningite(dd, s, cfg) |> dplyr::transmute(zs, maladie = "MENINGITE", statut, cas, taux_100k = taux)
  ) |> dplyr::mutate(zone = nom_zone(zs), .after = zs)
}
