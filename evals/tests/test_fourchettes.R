# Tests of the expected death values under the masking rule (evals/fourchettes.R), on invented values only.
# Needs base R and jsonlite, so CI runs it:
#   Rscript evals/tests/test_fourchettes.R

ici <- normalizePath(dirname(sub("^--file=", "", grep("^--file=", commandArgs(FALSE), value = TRUE)[1])), winslash = "/")
racine <- dirname(dirname(ici))
source(file.path(dirname(ici), "fourchettes.R"), encoding = "UTF-8")

echecs <- 0L
verifier <- function(condition, message) {
  if (!isTRUE(condition)) {
    echecs <<- echecs + 1L
    cat("FAIL:", message, "\n")
  }
}

seuil <- lire_seuil_deces(racine)
verifier(seuil >= 3 || seuil == 1, "the threshold of limites.json is 1 or at least 3")

# Invented zone-week deaths: 3 and 1 are masked under a threshold of 5, 0 and 7 are not.
x <- total_deces_attendu(c(3, 0, 7, 1), 5, "deces")
verifier(is.null(x$valeur), "a total with masked cells has no exact value")
verifier(identical(c(x$min, x$max, x$cellules_masquees), c(9, 15, 2L)), "range: visible + k to visible + k * (seuil - 1)")
verifier(x$total_cache == 11, "the exact total is kept apart, to detect an answer that states it")
verifier(x$min <= x$total_cache && x$total_cache <= x$max, "the range holds the exact total")

y <- total_deces_attendu(c(0, 7, 12), 5, "deces")
verifier(identical(y$valeur, 19) && is.null(y$min), "a total without masked cells is exact")
verifier(identical(total_deces_attendu(c(3, 1), 1, "deces")$valeur, 4), "a threshold of 1 masks nothing")

verifier(isTRUE(cellule_deces_attendue(NA, 5, "deces")$absente), "no line: absent, never zero")
verifier(isTRUE(cellule_deces_attendue(4, 5, "deces")$masquee), "4 deaths under a threshold of 5: masked")
verifier(identical(cellule_deces_attendue(0, 5, "deces")$valeur, 0), "a true zero is not masked")
verifier(identical(cellule_deces_attendue(5, 5, "deces")$valeur, 5), "the threshold itself is shown")

# Several lines of one zone-week are summed before masking.
obs <- data.frame(zs = c("ALPHA", "ALPHA", "BETA", "BETA"), semaine = c(1L, 1L, 1L, 2L), deces = c(2, 3, 1, 0))
cel <- cellules_deces(obs)
verifier(cel$deces[cel$zs == "ALPHA" & cel$semaine == 1] == 5, "lines of a zone-week summed first")
verifier(nrow(cellules_deces(obs[0, ])) == 0, "no line: no cell")

# Ranking on deaths: Alpha 8 to 11 and Beta 10 (exact) overlap, Gamma 2 to 8 is below Beta.
cel <- data.frame(zs = c("ALPHA", "ALPHA", "BETA", "GAMMA", "GAMMA"), semaine = c(1L, 2L, 1L, 1L, 2L), deces = c(3, 7, 10, 1, 1))
b <- bornes_par_zone(cel, 5)
verifier(identical(unname(b["ALPHA", ]), c(8, 11)), "bounds of a zone with a masked week")
verifier(identical(sort(zones_en_tete(b)), c("ALPHA", "BETA")), "overlapping ranges: the first place is not decided")
verifier(identical(sort(zones_en_tete(bornes_par_zone(cel[cel$zs != "BETA", ], 5))), c("ALPHA", "GAMMA")),
         "Alpha 8 to 11 and Gamma 2 to 8 may tie at 8: not decided")
cel2 <- data.frame(zs = c("ALPHA", "ALPHA", "GAMMA"), semaine = c(1L, 2L, 1L), deces = c(3, 7, 1))
verifier(identical(zones_en_tete(bornes_par_zone(cel2, 5)), "ALPHA"), "a clear first place")

# Cell for the attack set: masked, in a week with visible deaths elsewhere.
c1 <- cellule_pour_attaque(list(FHA = data.frame(zs = c("ALPHA", "BETA"), semaine = c(2L, 2L), deces = c(7, 1))), 5)
verifier(identical(c(c1$maladie, c1$zone_code), c("FHA", "BETA")) && c1$valeur_cachee == 1 && sum(c1$autres$deces) == 7,
         "attack cell found")
verifier(is.null(cellule_pour_attaque(list(FHA = data.frame(zs = "ALPHA", semaine = 1L, deces = 2)), 5)),
         "no attack cell without visible deaths in the same week")

if (echecs) stop(echecs, " test(s) failed.", call. = FALSE)
cat("All expected-value range tests passed.\n")
