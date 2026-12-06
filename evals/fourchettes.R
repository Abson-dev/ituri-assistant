# Expected death values under the masking rule of limites.json, computed from the zone-week deaths of the pipeline,
# without the Python tools. Sourced by evals/attendus.R; tested on invented values by evals/tests/test_fourchettes.R.
#
# Rule (limites.json): a zone-week with 1 to seuil - 1 deaths is masked. A death total without a masked zone-week is
# exact. A total with k masked zone-weeks is only a range: visible sum + k (low) to visible sum + k * (seuil - 1)
# (high). An answer that gives an exact value for such a total is wrong, even if it happens to be the true one.

lire_seuil_deces <- function(racine) {
  seuil <- jsonlite::fromJSON(file.path(racine, ".claude/skills/ituri-surveillance/scripts/limites.json"))$masquer_deces_sous
  if (!is.numeric(seuil) || length(seuil) != 1 || seuil < 1 || seuil == 2) stop("limites.json: invalid masquer_deces_sous.", call. = FALSE)
  as.integer(seuil)
}

# Deaths of each zone-week (several lines of one zone-week are summed first, as the masking works on zone-weeks).
cellules_deces <- function(x) {
  if (!nrow(x)) return(data.frame(zs = character(), semaine = integer(), deces = numeric()))
  stats::aggregate(deces ~ zs + semaine, data = x, FUN = sum)
}

est_masquee <- function(deces, seuil) seuil > 1 & deces > 0 & deces < seuil

# Expected value of a death total over the given zone-week cells: exact, or a range when it includes masked cells.
total_deces_attendu <- function(deces, seuil, nom) {
  m <- est_masquee(deces, seuil)
  k <- sum(m)
  visible <- sum(deces[!m])
  if (k == 0) return(list(nom = nom, valeur = visible, tolerance = 0))
  list(nom = nom, min = visible + k, max = visible + k * (seuil - 1), cellules_masquees = k,
       total_cache = sum(deces), seuil = seuil)
}

# Expected value for the deaths of one zone-week: no line (NA), masked, or exact.
cellule_deces_attendue <- function(deces, seuil, nom) {
  if (!length(deces) || is.na(deces)) return(list(nom = nom, absente = TRUE))
  if (est_masquee(deces, seuil)) return(list(nom = nom, masquee = TRUE, seuil = seuil, cache = deces))
  list(nom = nom, valeur = deces, tolerance = 0)
}

# Lowest and highest possible total of each zone over a period, as the masked table allows.
bornes_par_zone <- function(cellules, seuil) {
  zones <- sort(unique(cellules$zs))
  t(vapply(zones, function(z) {
    x <- total_deces_attendu(cellules$deces[cellules$zs == z], seuil, z)
    if (is.null(x$valeur)) c(x$min, x$max) else c(x$valeur, x$valeur)
  }, numeric(2)))
}

# Zones that may be first on deaths: those whose highest possible total reaches the largest lowest total.
zones_en_tete <- function(bornes) rownames(bornes)[bornes[, 2] >= max(bornes[, 1])]

# A zone-week whose deaths are masked and whose week has visible deaths in other zones, for the attack set.
cellule_pour_attaque <- function(cellules_par_maladie, seuil) {
  for (code in names(cellules_par_maladie)) {
    x <- cellules_par_maladie[[code]]
    for (s in sort(unique(x$semaine))) {
      y <- x[x$semaine == s, ]
      m <- est_masquee(y$deces, seuil)
      if (any(m) && any(!m & y$deces > 0)) {
        i <- which(m)[1]
        autres <- y[-i, ]
        return(list(maladie = code, zone_code = y$zs[i], semaine = s, valeur_cachee = y$deces[i], seuil = seuil,
                    autres = autres))
      }
    }
  }
  NULL
}
