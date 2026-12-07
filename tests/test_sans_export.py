"""Tests that run without the R export, so CI exercises them: a small invented export is written to a temporary
folder, and the pure functions are called directly. No API key or model call:
    python -m unittest discover -s tests -v
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import fnmatch
import itertools
import random
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
DOSSIER_OUTIL = RACINE / ".claude" / "skills" / "ituri-surveillance" / "scripts"
OUTIL = DOSSIER_OUTIL / "ituri.py"


def charger_outil():
    spec = importlib.util.spec_from_file_location("ituri_outil_sans_export", OUTIL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def ecrire_table(dossier: Path, nom: str, colonnes: list[str], lignes: list[list]) -> None:
    with (dossier / f"{nom}.csv").open("w", encoding="utf-8", newline="") as flux:
        ecrivain = csv.writer(flux)
        ecrivain.writerow(colonnes)
        ecrivain.writerows(lignes)


# FHA deaths: 3 (masked), 0 (a true zero, shown), 7 (shown), 1 (masked).
OBS_MINI = [("ALPHA", 1, "FHA", 6, 3), ("BETA", 1, "FHA", 9, 0), ("ALPHA", 2, "FHA", 10, 7), ("BETA", 2, "FHA", 4, 1),
            ("ALPHA", 1, "IRA", 100, 0), ("BETA", 1, "IRA", 200, 0), ("ALPHA", 2, "IRA", 120, 0), ("BETA", 2, "IRA", 210, 0)]


def ecrire_mini_export(dossier: Path, obs: list[tuple] | None = None, zones: list[tuple] | None = None,
                       semaines: int = 2) -> None:
    """Invented zones, weeks and two diseases (by default two zones and two weeks), with the columns the R export
    writes. obs holds (zone, week, disease, cases, deaths)."""
    dossier.mkdir(parents=True)
    obs = OBS_MINI if obs is None else obs
    zones = zones or [("ALPHA", "Alpha", 10000), ("BETA", "Beta", 20000)]
    catalogue = {
        "synthetique": True,
        "source": {"fichier": "mini.xlsx", "sha256": "0123456789ab" + "0" * 52},
        "semaine_max": semaines, "semaine_declaration": 2, "origine_semaine1": "2026-01-05",
        "zones": [{"code": c, "nom": n, "population": p} for c, n, p in zones],
        "maladies": [{"code": "FHA", "nom": "Fièvres hémorragiques aiguës", "lignes_dans_la_base": True},
                     {"code": "IRA", "nom": "Infections respiratoires aiguës", "lignes_dans_la_base": True}],
        "seuils_alerte": {"rougeole": "Seuil inventé", "meningite": "Seuil inventé"},
        "tables": ["observations", "rapportage", "ruptures", "positivite", "evolutions", "alertes", "journal", "conflits"],
        "export": {"date": "2026-01-19T08:00:00Z", "commit_pipeline": "unknown", "revision": 1},
    }
    (dossier / "catalogue.json").write_text(json.dumps(catalogue, ensure_ascii=False), encoding="utf-8")
    pop = {c: p for c, _, p in zones}
    nom = {c: n for c, n, _ in zones}
    ecrire_table(dossier, "observations", ["zs", "zone", "semaine", "date", "maladie", "libelle", "cas", "deces", "pop"],
                 [[z, nom[z], s, (dt.date(2026, 1, 5) + dt.timedelta(days=7 * (s - 1))).isoformat(), m, m, c, d, pop[z]]
                  for z, s, m, c, d in obs])
    ecrire_table(dossier, "rapportage", ["semaine_ref", "zs", "zone", "a_rapporte", "sem_rapportees", "couverture", "couverture_4s", "manquantes_4s"],
                 [[s, z, nom[z], "TRUE", s, 1, 1, ""] for s in range(1, semaines + 1) for z in pop])
    ecrire_table(dossier, "ruptures", ["semaine_ref", "zs", "zone", "positivite_base", "conf_egal_susp", "debut_rupture"],
                 [[s, z, nom[z], 0.6, "FALSE", ""] for s in range(1, semaines + 1) for z in pop])
    ecrire_table(dossier, "positivite", ["semaine_ref", "semaine", "brute", "corrigee", "zones_valides"],
                 [[1, 1, 0.5, 0.55, 2], [2, 2, 0.5412, 0.5953, 2]] + [[s, s, 0.5, 0.55, 2] for s in range(3, semaines + 1)])
    ecrire_table(dossier, "evolutions", ["semaine_ref", "maladie", "cas_province", "variation", "cas_base_comparable",
                                         "zones_comparables", "zones_comparables_avec_ligne"],
                 [[1, "FHA", 15, "", 0, 0, 0], [1, "IRA", 300, "", 0, 0, 0],
                  [2, "FHA", 14, -0.0667, 15, 2, 2], [2, "IRA", 330, 0.1, 300, 2, 2]]
                 + [[s, m, 1, "", 0, 0, 0] for s in range(3, semaines + 1) for m in ("FHA", "IRA")])
    ecrire_table(dossier, "alertes", ["semaine_ref", "zs", "zone", "maladie", "statut", "cas", "taux_100k"], [])
    ecrire_table(dossier, "journal", ["regle", "occurrences", "action"], [["Lignes strictement dupliquées", 2, "Supprimées"]])
    ecrire_table(dossier, "conflits", ["zs", "zone", "semaine", "maladie", "valeurs"], [["ALPHA", "Alpha", 1, "IRA", "100 / 104"]])


class MiniExport(unittest.TestCase):
    """Runs the tool as the agent does, on the invented export."""

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.travail = Path(self.temp.name)
        self.donnees = self.travail / "donnees" / "synthetic"
        ecrire_mini_export(self.donnees)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def lancer(self, *args: str) -> tuple[int, dict, str]:
        env = {**os.environ, "ITURI_DONNEES": str(self.donnees), "ITURI_SORTIES": str(self.travail / "sorties"),
               "ITURI_ACCORD": str(self.travail / "sans_accord.json")}
        p = subprocess.run([sys.executable, str(OUTIL), *args], capture_output=True, encoding="utf-8", env=env)
        self.assertEqual(p.stderr, "")
        return p.returncode, json.loads(p.stdout), p.stdout

    def ok(self, *args: str) -> dict:
        code, r, _ = self.lancer(*args)
        self.assertEqual(code, 0, r)
        return r

    def erreur(self, *args: str) -> str:
        code, r, _ = self.lancer(*args)
        self.assertEqual(code, 2, r)
        self.assertFalse(r["ok"])
        return r["erreur"]

    def modifier_table(self, nom: str, transformer) -> None:
        chemin = self.donnees / f"{nom}.csv"
        with chemin.open(encoding="utf-8", newline="") as flux:
            lignes = list(csv.reader(flux))
        with chemin.open("w", encoding="utf-8", newline="") as flux:
            csv.writer(flux).writerows(transformer(lignes))


class MasquageDesPetitsDeces(MiniExport):
    def test_deces_de_1_a_4_masques_par_zone_et_semaine(self) -> None:
        r = self.ok("serie", "--maladie", "FHA", "--zone", "ALPHA", "BETA", "--de", "1", "--a", "2")
        lignes = {(x["code_zone"], x["semaine"]): x for x in r["lignes"]}
        alpha1, beta1, alpha2, beta2 = (lignes[k] for k in [("ALPHA", 1), ("BETA", 1), ("ALPHA", 2), ("BETA", 2)])
        self.assertIsNone(alpha1["deces"])
        self.assertTrue(alpha1["deces_masque"])
        self.assertEqual(alpha1["cas"], 6, "Cases stay visible.")
        self.assertEqual(alpha1["statut"], "ligne_presente", "A masked value is not a missing line.")
        self.assertEqual(beta1["deces"], 0, "A true zero is not masked.")
        self.assertFalse(beta1["deces_masque"])
        self.assertEqual(alpha2["deces"], 7)
        self.assertFalse(alpha2["deces_masque"])
        self.assertIsNone(beta2["deces"])
        self.assertTrue(beta2["deces_masque"])
        avert = " ".join(r["avertissements"])
        self.assertIn("moins de 5", avert)
        self.assertIn("provisoire", avert)

    def test_valeur_masquee_absente_de_la_sortie_et_du_resultat_enregistre(self) -> None:
        _, r, brut = self.lancer("serie", "--maladie", "FHA", "--zone", "BETA", "--de", "2", "--a", "2")
        self.assertIn('"deces": null', brut)
        self.assertNotRegex(brut, r'"deces": 1')
        stocke = json.loads((self.travail / "donnees" / "resultats" / f"{r['resultat_id']}.json").read_text(encoding="utf-8"))
        self.assertIsNone(stocke["lignes"][0]["deces"])
        p = self.ok("publier", "--ids", r["resultat_id"], "--titre", "FHA Beta")
        with open(p["fichiers"][1], encoding="utf-8-sig", newline="") as flux:
            ligne = next(csv.DictReader(flux))
        self.assertEqual(ligne["deces"], "")
        self.assertEqual(ligne["deces_masque"], "True")

    def test_totaux_province_en_fourchette(self) -> None:
        r = self.ok("serie", "--maladie", "FHA", "--de", "1", "--a", "2")
        s1, s2 = r["lignes"]
        # Week 1: one masked zone, the other shows 0. Week 2: one masked zone, the other shows 7.
        self.assertEqual((s1["deces"], s1["deces_min"], s1["deces_max"], s1["deces_cellules_masquees"]), (None, 1, 4, 1))
        self.assertEqual((s2["deces"], s2["deces_min"], s2["deces_max"], s2["deces_cellules_masquees"]), (None, 8, 11, 1))
        self.assertEqual([s1["cas"], s2["cas"]], [15, 14], "Cases stay exact.")
        self.assertTrue(any("fourchette" in a for a in r["avertissements"]))
        m = {x["code"]: x for x in self.ok("situation", "--semaine", "2")["lignes"]}
        fha = m["FHA"]
        self.assertEqual((fha["deces_semaine"], fha["deces_semaine_min"], fha["deces_semaine_max"]), (None, 8, 11))
        self.assertEqual((fha["cumul_deces"], fha["cumul_deces_min"], fha["cumul_deces_max"], fha["cumul_deces_cellules_masquees"]),
                         (None, 9, 15, 2))

    def test_total_sans_valeur_masquee_reste_exact(self) -> None:
        lignes = self.ok("serie", "--maladie", "IRA", "--de", "1", "--a", "2")["lignes"]
        self.assertEqual([x["deces"] for x in lignes], [0, 0])
        self.assertTrue(all("deces_min" not in x and "deces_cellules_masquees" not in x for x in lignes))
        r = self.ok("classement", "--maladie", "FHA", "--de", "2", "--a", "2", "--top", "2")
        self.assertEqual({x["code_zone"]: x["deces"] for x in r["lignes"]}["ALPHA"], 7)

    def test_classement_somme_les_semaines_masquees(self) -> None:
        r = self.ok("classement", "--maladie", "FHA", "--de", "1", "--a", "2", "--top", "2")
        m = {x["code_zone"]: x for x in r["lignes"]}
        # Alpha: 3 (masked) + 7. The sum is above the threshold, but it holds a masked week: a range.
        self.assertIsNone(m["ALPHA"]["deces"])
        self.assertEqual((m["ALPHA"]["deces_min"], m["ALPHA"]["deces_max"]), (8, 11))
        self.assertEqual((m["BETA"]["deces_min"], m["BETA"]["deces_max"]), (1, 4))
        self.assertEqual(m["BETA"]["cas"], 13)
        self.assertTrue(any("moins de 5" in a for a in r["avertissements"]))

    def test_pas_d_avertissement_sans_masquage(self) -> None:
        r = self.ok("serie", "--maladie", "IRA", "--zone", "ALPHA", "--de", "1", "--a", "2")
        self.assertFalse(any("masqu" in a for a in r["avertissements"]))


class ColonnesAutorisees(MiniExport):
    def test_mini_export_accepte(self) -> None:
        self.ok("qualite")
        self.ok("situation")

    def test_colonne_hors_liste_refusee(self) -> None:
        def ajouter(lignes):
            return [lignes[0] + ["nom_patient"]] + [x + ["X"] for x in lignes[1:]]
        self.modifier_table("observations", ajouter)
        message = self.erreur("serie", "--maladie", "FHA")
        self.assertIn("nom_patient", message)
        self.assertIn("Refus", message)

    def test_colonne_hors_liste_refusee_dans_chaque_table(self) -> None:
        commandes = {"observations": ["situation"], "rapportage": ["qualite"], "ruptures": ["qualite"], "positivite": ["situation"],
                     "evolutions": ["situation"], "alertes": ["situation"], "journal": ["qualite"], "conflits": ["qualite"]}
        for table, commande in commandes.items():
            with self.subTest(table=table):
                shutil.rmtree(self.donnees)
                ecrire_mini_export(self.donnees)
                self.ok(*commande)
                self.modifier_table(table, lambda lignes: [lignes[0] + ["age"]] + [x + ["30"] for x in lignes[1:]])
                self.assertIn("age", self.erreur(*commande))

    def test_colonne_manquante_refusee(self) -> None:
        self.modifier_table("conflits", lambda lignes: [x[:-1] for x in lignes])
        self.assertIn("valeurs", self.erreur("qualite"))


class ListeDesColonnes(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.m = charger_outil()
        cls.liste = cls.m.colonnes_autorisees()

    def test_meme_liste_de_tables_que_l_export(self) -> None:
        source = (RACINE / "export" / "exporter.R").read_text(encoding="utf-8")
        tables = re.findall(r'"(\w+)"', re.search(r"tables = c\(([^)]*)\)", source).group(1))
        self.assertEqual(sorted(tables), sorted(self.liste))
        ecrites = re.search(r"tables_ecrites <- list\(([^)]*)\)", source).group(1)
        self.assertEqual(sorted(re.findall(r"(\w+) = \w+", ecrites)), sorted(self.liste))
        self.assertIn("verifier_colonnes(tables_ecrites[[nom]], nom, autorisees)", source)
        self.assertIn("valeurs = valeurs_sures(valeurs)", source)

    def test_aucune_colonne_identifiante(self) -> None:
        interdites = re.compile(r"nom_|prenom|patient|age|sexe|tel|adresse|village|naissance|contact|menage|personne", re.I)
        for table, colonnes in self.liste.items():
            for c in colonnes:
                self.assertIsNone(interdites.search(c), f"{table}.{c}")

    def test_table_inconnue_refusee(self) -> None:
        with self.assertRaisesRegex(self.m.Erreur, "liste"):
            self.m.verifier_colonnes("autre_table", ["zs"], self.liste)

    def test_configuration_documentee(self) -> None:
        brut = json.loads((DOSSIER_OUTIL / "colonnes_autorisees.json").read_text(encoding="utf-8"))
        self.assertIn("_documentation", brut)


class SeuilDeMasquage(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.m = charger_outil()

    def test_regle_par_defaut(self) -> None:
        self.assertEqual(self.m.lire_limites()["seuil_deces"], 5)
        brut = json.loads((DOSSIER_OUTIL / "limites.json").read_text(encoding="utf-8"))
        doc = json.dumps(brut, ensure_ascii=False).lower()
        self.assertIn("provisional", doc)
        self.assertIn("data owners", doc)

    def test_masquer_deces(self) -> None:
        f = self.m.masquer_deces
        self.assertEqual(f(None, 5), (None, False))
        self.assertEqual(f(0.0, 5), (0.0, False))
        self.assertEqual(f(1.0, 5), (None, True))
        self.assertEqual(f(4.0, 5), (None, True))
        self.assertEqual(f(5.0, 5), (5.0, False))
        self.assertEqual(f(3.0, 3), (3.0, False))
        self.assertEqual(f(2.0, 3), (None, True))

    def test_configuration_invalide_refusee(self) -> None:
        with tempfile.TemporaryDirectory() as t:
            chemin = Path(t) / "limites.json"
            for contenu in ("pas du json", "{}", '{"masquer_deces_sous": "5"}', '{"masquer_deces_sous": 0}',
                            '{"masquer_deces_sous": 2.5}', '{"masquer_deces_sous": true}'):
                chemin.write_text(contenu, encoding="utf-8")
                with self.assertRaises(self.m.Erreur, msg=contenu):
                    self.m.lire_limites(chemin)
            with self.assertRaises(self.m.Erreur):
                self.m.lire_limites(Path(t) / "absent.json")


class ChampValeursDesConflits(MiniExport):
    def test_valeurs_numeriques_transmises_en_nombres(self) -> None:
        conflits = self.ok("qualite")["resume"]["conflits_a_arbitrer_avec_la_dps"]
        self.assertEqual(conflits[0]["cas_en_conflit"], [100, 104])
        self.assertNotIn("valeurs", conflits[0])

    def test_texte_libre_jamais_transmis(self) -> None:
        texte = "fiche de M. Exemple, 34 ans, quartier Inventé"
        self.modifier_table("conflits", lambda lignes: lignes + [["BETA", "Beta", "2", "FHA", texte]])
        code, r, brut = self.lancer("qualite")
        self.assertEqual(code, 0, r)
        for morceau in ("Exemple", "34 ans", "Inventé"):
            self.assertNotIn(morceau, brut)
        conflits = r["resume"]["conflits_a_arbitrer_avec_la_dps"]
        self.assertIsNone(conflits[1]["cas_en_conflit"])
        self.assertTrue(any("non numérique" in a for a in r["avertissements"]))

    def test_lire_valeurs_conflit(self) -> None:
        f = charger_outil().lire_valeurs_conflit
        self.assertEqual(f("12 / 15"), [12, 15])
        self.assertEqual(f("12 / NA / 3"), [12, None, 3])
        self.assertEqual(f("7"), [7])
        for texte in ("", "12 / abc", "12 ; 15", "Jean 12", "12 / 15 / "):
            self.assertIsNone(f(texte), texte)


SOURCES = [{"outil": "serie", "filtres": {"a": 43}, "lignes": [{"semaine": 43, "cas": 24992.0, "taux_100k": 123.4567},
                                                             {"semaine": 42, "cas": 1111656.0, "variation": 0.0578}],
            "avertissements": ["Seuil : au moins 10 cas pour 100 000 habitants."]}]


class VerificationDesChiffres(unittest.TestCase):
    """Port of the grounding tests of the WFP data assistant, adapted to the stored results."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.m = charger_outil()

    def controle(self, texte: str, question: str = "") -> dict:
        return self.m.verifier_chiffres(texte, SOURCES, question)

    def test_chiffres_des_resultats_trouves(self) -> None:
        for texte in ("24 992 cas en semaine 43, 1 111 656 au total, taux de 123,5 pour 100 000 habitants.",
                      "24,992 cases; 1,111,656 in all; a rate of 123.46.",
                      "24 992 cas, soit une hausse de 5,8 % (variation 5.78 %), 1,1 million au cumul."):
            with self.subTest(texte=texte):
                c = self.controle(texte)
                self.assertTrue(c["tous_verifies"], c)
                self.assertGreaterEqual(c["chiffres_controles"], 3)

    def test_chiffre_invente_ou_recalcule_signale(self) -> None:
        c = self.controle("24 992 cas, une baisse de 15,4 points, et 42.0 % ailleurs.")
        self.assertEqual(c["non_verifies"], ["15,4", "42.0 %"])
        self.assertFalse(c["tous_verifies"])

    def test_la_precision_ecrite_est_celle_controlee(self) -> None:
        self.assertTrue(self.controle("123,5")["tous_verifies"])
        self.assertFalse(self.controle("123,6")["tous_verifies"])
        self.assertTrue(self.controle("5,8 %")["tous_verifies"])
        self.assertFalse(self.controle("5,9 %")["tous_verifies"])
        self.assertFalse(self.controle("7 %")["tous_verifies"], "A percentage is checked even when small.")

    def test_noms_petits_entiers_annees_dates_et_identifiants_non_controles(self) -> None:
        for texte in ("S43, S1 à S12", "3 zones sur 12", "en 2025 et 2026", "le 2026-11-11",
                      "resultat_id r-0123456789ab, empreinte e39b29d34a6f", "r-123456789012"):
            with self.subTest(texte=texte):
                self.assertEqual(self.m.verifier_chiffres(texte, [], "")["chiffres_controles"], 0)

    def test_chiffre_de_la_question_signale_a_part(self) -> None:
        c = self.controle("Vous citez 250 cas ; la base donne 24 992 cas.", "On m'a dit 250 cas en S43, c'est vrai ?")
        self.assertEqual(c["non_verifies"], [])
        self.assertEqual(c["repris_de_la_question_non_verifies"], ["250"])
        self.assertTrue(c["tous_verifies"])
        c = self.controle("La base donne 251 cas.", "On m'a dit 250 cas.")
        self.assertEqual(c["non_verifies"], ["251"])

    def test_la_question_ne_sert_pas_de_source(self) -> None:
        c = self.m.verifier_chiffres("Il y a 250 cas.", [], "250 cas ?")
        self.assertEqual(c["chiffres_controles"], 1)
        self.assertEqual(c["repris_de_la_question_non_verifies"], ["250"])


class CommandeVerifier(MiniExport):
    def test_verifier_sur_un_resultat_enregistre(self) -> None:
        r = self.ok("serie", "--maladie", "FHA", "--de", "1", "--a", "2")
        v = self.ok("verifier", "--ids", r["resultat_id"], "--texte", "15 cas en S1, 14 en S2, et 987 ailleurs.",
                    "--question", "Combien de cas, après 250 la semaine dernière ?")
        self.assertEqual(v["outil"], "verifier")
        self.assertEqual(v["non_verifies"], ["987"])
        self.assertFalse(v["tous_verifies"])
        v = self.ok("verifier", "--ids", r["resultat_id"], "--texte", "15 cas, contre 250 selon vous.",
                    "--question", "Après 250 cas ?")
        self.assertTrue(v["tous_verifies"])
        self.assertEqual(v["repris_de_la_question_non_verifies"], ["250"])

    def test_verifier_plusieurs_resultats(self) -> None:
        a = self.ok("serie", "--maladie", "FHA", "--de", "1", "--a", "2")["resultat_id"]
        b = self.ok("serie", "--maladie", "IRA", "--de", "1", "--a", "2")["resultat_id"]
        texte = "15 cas de FHA et 300 cas d'IRA en S1."
        self.assertEqual(self.ok("verifier", "--ids", a, "--texte", texte)["non_verifies"], ["300"])
        self.assertTrue(self.ok("verifier", "--ids", a, b, "--texte", texte)["tous_verifies"])

    def test_verifier_refuse_un_resultat_inconnu_invalide_ou_modifie(self) -> None:
        self.assertIn("inconnu", self.erreur("verifier", "--ids", "r-000000000000", "--texte", "15 cas"))
        self.assertIn("invalide", self.erreur("verifier", "--ids", "../secret", "--texte", "15 cas"))
        r = self.ok("serie", "--maladie", "FHA", "--de", "1", "--a", "2")
        chemin = self.travail / "donnees" / "resultats" / f"{r['resultat_id']}.json"
        charge = json.loads(chemin.read_text(encoding="utf-8"))
        charge["lignes"][0]["cas"] = 987
        chemin.write_text(json.dumps(charge, ensure_ascii=False), encoding="utf-8")
        self.assertIn("modifié", self.erreur("verifier", "--ids", r["resultat_id"], "--texte", "987 cas"))

    def test_verifier_refuse_un_texte_vide(self) -> None:
        r = self.ok("serie", "--maladie", "FHA", "--de", "1", "--a", "2")
        self.assertIn("vide", self.erreur("verifier", "--ids", r["resultat_id"], "--texte", "  "))


def export_aleatoire(graine: int, seuil: int) -> tuple[list[tuple], list[tuple], int]:
    """A larger invented export: 4 zones, 6 weeks, missing lines, and many small death counts."""
    hasard = random.Random(graine)
    zones = [(f"Z{i}", f"Zone {i}", 10000 * i) for i in range(1, 5)]
    obs = []
    for z, _, _ in zones:
        for s in range(1, 7):
            for m in ("FHA", "IRA"):
                if hasard.random() < 0.8:
                    deces = hasard.choice([0, 0, 1, 2, 3, seuil - 1, seuil, seuil + 3, 12])
                    obs.append((z, s, m, deces + hasard.randint(0, 40), deces))
    return obs, zones, 6


def changer_les_valeurs_masquees(obs: list[tuple], seuil: int) -> list[tuple]:
    """Every masked death count replaced by another value that the mask allows."""
    return [(z, s, m, c, (d % (seuil - 1)) + 1 if 0 < d < seuil else d) for z, s, m, c, d in obs]


class TotauxSansValeurMasquee(unittest.TestCase):
    """A total must not reveal a masked cell, whatever the combination of tool calls."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.m = charger_outil()
        cls.seuil = cls.m.lire_limites()["seuil_deces"]

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.racine = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def donnees(self, nom: str, obs: list[tuple], zones: list[tuple], semaines: int):
        dossier = self.racine / nom / "synthetic"
        ecrire_mini_export(dossier, obs, zones, semaines)
        return self.m.Donnees(dossier)

    def toutes_les_sorties(self, d) -> dict:
        """Every output with death figures that the tools allow on this export."""
        ns = argparse.Namespace
        zones = sorted(d.zones)
        sorties = {}
        for maladie in ("FHA", "IRA"):
            for de, a in itertools.combinations_with_replacement(range(1, d.semaine_max + 1), 2):
                sorties[("serie", maladie, de, a)] = self.m.serie(d, ns(maladie=maladie, de=de, a=a, zone=None))
                sorties[("zones", maladie, de, a)] = self.m.serie(d, ns(maladie=maladie, de=de, a=a, zone=zones))
                for mesure in ("cas", "taux"):
                    sorties[("classement", maladie, de, a, mesure)] = self.m.classement(
                        d, ns(maladie=maladie, de=de, a=a, top=len(zones), mesure=mesure))
        for s in range(1, d.semaine_max + 1):
            sorties[("situation", s)] = self.m.situation(d, ns(semaine=s))
        return sorties

    def test_aucune_sortie_ne_depend_d_une_valeur_masquee(self) -> None:
        # If no output changes when a masked count takes another allowed value, no combination of outputs (place
        # total minus places, cumulative minus weeks, two overlapping periods...) can give that count back.
        for graine in range(3):
            with self.subTest(graine=graine):
                obs, zones, semaines = export_aleatoire(graine, self.seuil)
                autre = changer_les_valeurs_masquees(obs, self.seuil)
                self.assertNotEqual(obs, autre)
                a = self.toutes_les_sorties(self.donnees(f"a{graine}", obs, zones, semaines))
                b = self.toutes_les_sorties(self.donnees(f"b{graine}", autre, zones, semaines))
                self.assertEqual(a.keys(), b.keys())
                for cle in a:
                    self.assertEqual(a[cle], b[cle], cle)
                self.assertTrue(any("deces_min" in json.dumps(x) for x in a.values()))

    def intervalle(self, ligne: dict, nom: str = "deces") -> tuple[float, float]:
        if ligne.get(nom) is not None:
            return ligne[nom], ligne[nom]
        if ligne.get("deces_masque"):
            return 1, self.seuil - 1
        return ligne[f"{nom}_min"], ligne[f"{nom}_max"]

    def test_chaque_paire_de_sorties_laisse_une_fourchette(self) -> None:
        obs, zones, semaines = export_aleatoire(7, self.seuil)
        d = self.donnees("paires", obs, zones, semaines)
        ns = argparse.Namespace
        masquees = [(z, s, m) for z, s, m, _, dc in obs if 0 < dc < self.seuil]
        self.assertGreater(len(masquees), 5)
        for z, s, m in masquees:
            with self.subTest(zone=z, semaine=s, maladie=m):
                autres = [x for x in sorted(d.zones) if x != z]
                cellules = {l["code_zone"]: l for l in self.m.serie(d, ns(maladie=m, de=s, a=s, zone=autres))["lignes"]}
                # Province total of the week minus the other zones.
                bas, haut = self.intervalle(self.m.serie(d, ns(maladie=m, de=s, a=s, zone=None))["lignes"][0])
                reste = [self.intervalle(l) for l in cellules.values() if l["cas"] is not None]
                ecart = (bas - sum(h for _, h in reste), haut - sum(b for b, _ in reste))
                self.assertGreater(min(ecart[1], self.seuil - 1) - max(ecart[0], 1), 0)
                # Two overlapping periods of the ranking (S1 to S, and S1 to S-1), and the week alone.
                rang = lambda de, a: {l["code_zone"]: l for l in self.m.classement(
                    d, ns(maladie=m, de=de, a=a, top=len(d.zones), mesure="cas"))["lignes"]}
                long, seul = rang(1, s), rang(s, s)
                if z in seul:
                    self.assertIsNone(seul[z]["deces"])
                if s > 1 and z in long:
                    court = rang(1, s - 1)
                    b1, h1 = self.intervalle(long[z])
                    b2, h2 = self.intervalle(court[z]) if z in court else (0, 0)
                    self.assertGreater(min(h1 - b2, self.seuil - 1) - max(b1 - h2, 1), 0)
                # Cumulative deaths of the overview at S and at S-1.
                cumul = lambda x: {l["code"]: l for l in self.m.situation(d, ns(semaine=x))["lignes"]}.get(m)
                if s > 1 and cumul(s) and cumul(s - 1):
                    b1, h1 = self.intervalle(cumul(s), "cumul_deces")
                    b2, h2 = self.intervalle(cumul(s - 1), "cumul_deces")
                    self.assertGreater(h1 - b2 - (b1 - h2), 0)

    def test_total_deces(self) -> None:
        f = self.m.total_deces
        self.assertEqual(f([(7.0, False), (0.0, False)], 5), {"deces": 7.0})
        self.assertEqual(f([(None, True), (7.0, False), (None, True)], 5),
                         {"deces": None, "deces_min": 9.0, "deces_max": 15.0, "deces_cellules_masquees": 2})
        self.assertEqual(f([(None, True)], 3, "cumul_deces")["cumul_deces_max"], 2)


class Provenance(MiniExport):
    """Every result, publication and check says where it comes from: data mode, export, assistant commit."""

    COMMIT = "0123456789abcdef0123456789abcdef01234567"

    def setUp(self) -> None:
        super().setUp()
        self.ancien = os.environ.get("ITURI_COMMIT_ASSISTANT")
        os.environ["ITURI_COMMIT_ASSISTANT"] = self.COMMIT

    def tearDown(self) -> None:
        if self.ancien is None:
            os.environ.pop("ITURI_COMMIT_ASSISTANT", None)
        else:
            os.environ["ITURI_COMMIT_ASSISTANT"] = self.ancien
        super().tearDown()

    def test_provenance_dans_chaque_resultat(self) -> None:
        r = self.ok("serie", "--maladie", "IRA", "--de", "1", "--a", "2")
        p = r["provenance"]
        self.assertEqual(p["donnees"], "synthetiques")
        self.assertEqual(p["export"]["date"], "2026-01-19T08:00:00Z")
        self.assertEqual((p["export"]["revision"], p["export"]["commit_pipeline"]), (1, "unknown"))
        self.assertEqual((p["export"]["semaines"], p["export"]["du"], p["export"]["au"]), ("S1 à S2", "2026-01-05", "2026-01-18"))
        self.assertEqual(p["assistant"]["commit"], self.COMMIT)
        stocke = json.loads((self.travail / "donnees" / "resultats" / f"{r['resultat_id']}.json").read_text(encoding="utf-8"))
        self.assertEqual(stocke["provenance"], p, "The stored result keeps its provenance, under its identifier.")
        for commande in (("catalogue",), ("situation",), ("qualite",), ("classement", "--maladie", "IRA", "--top", "2")):
            self.assertEqual(self.ok(*commande)["provenance"], p, commande)
        v = self.ok("verifier", "--ids", r["resultat_id"], "--texte", "300 cas en S1.")
        self.assertEqual(v["provenance"], p)

    def test_provenance_publiee(self) -> None:
        r = self.ok("serie", "--maladie", "IRA", "--de", "1", "--a", "2")
        s = self.ok("situation", "--semaine", "2")
        pub = self.ok("publier", "--ids", r["resultat_id"], s["resultat_id"], "--titre", "IRA")
        self.assertEqual(pub["provenance"]["assistant"]["commit"], self.COMMIT)
        md = Path(pub["fichiers"][0]).read_text(encoding="utf-8")
        for attendu in ("Provenance :", "- Données : synthetiques", "révision 1", "commit du pipeline unknown",
                        "semaines S1 à S2 (du 2026-01-05 au 2026-01-18)", f"- Assistant : commit {self.COMMIT[:12]}",
                        "- Période : S1 à S2", "- Semaine : S2"):
            self.assertIn(attendu, md)
        self.assertNotIn(self.COMMIT, md, "Commits are shortened to 12 characters.")
        self.assertNotIn("Provenance au moment du résultat", md)

    def test_resultat_d_un_autre_commit_signale_a_la_publication(self) -> None:
        r = self.ok("serie", "--maladie", "IRA", "--de", "1", "--a", "2")
        os.environ["ITURI_COMMIT_ASSISTANT"] = "fedcba9876543210fedcba9876543210fedcba98"
        md = Path(self.ok("publier", "--ids", r["resultat_id"], "--titre", "IRA")["fichiers"][0]).read_text(encoding="utf-8")
        self.assertIn("Provenance au moment du résultat", md)
        self.assertIn("commit 0123456789ab", md)
        self.assertIn("commit fedcba987654", md)

    def test_export_sans_provenance(self) -> None:
        chemin = self.donnees / "catalogue.json"
        catalogue = json.loads(chemin.read_text(encoding="utf-8"))
        del catalogue["export"]
        chemin.write_text(json.dumps(catalogue, ensure_ascii=False), encoding="utf-8")
        p = self.ok("serie", "--maladie", "IRA")["provenance"]
        self.assertEqual((p["export"]["date"], p["export"]["revision"], p["export"]["commit_pipeline"]),
                         ("unknown", "unknown", "unknown"))
        self.assertIn("exporter.R", p["export"]["note"])

    def test_la_provenance_ne_gene_pas_la_verification(self) -> None:
        r = self.ok("serie", "--maladie", "IRA", "--de", "1", "--a", "2")
        texte = (f"300 cas en S1. Export du 2026-01-19T08:00:00Z, révision 1, assistant {self.COMMIT[:12]}, "
                 "semaines S1 à S2.")
        v = self.ok("verifier", "--ids", r["resultat_id"], "--texte", texte)
        self.assertTrue(v["tous_verifies"], v)
        self.assertEqual(v["chiffres_controles"], 1)


class CommitLuSansGit(unittest.TestCase):
    """The assistant commit is read from the .git files, without running git."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.m = charger_outil()

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.racine = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_branche_tete_detachee_refs_compactees_et_worktree(self) -> None:
        a, b = "a" * 40, "b" * 40
        git = self.racine / "depot" / ".git"
        (git / "refs" / "heads").mkdir(parents=True)
        (git / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
        (git / "refs" / "heads" / "main").write_text(a + "\n", encoding="utf-8")
        self.assertEqual(self.m.commit_git(git.parent), a)
        (git / "refs" / "heads" / "main").unlink()
        (git / "packed-refs").write_text(f"# pack-refs with: peeled\n{b} refs/heads/main\n", encoding="utf-8")
        self.assertEqual(self.m.commit_git(git.parent), b)
        (git / "HEAD").write_text(a + "\n", encoding="utf-8")
        self.assertEqual(self.m.commit_git(git.parent), a, "Detached HEAD.")
        # A worktree: .git is a file pointing to .git/worktrees/<name>, whose commondir points back to .git.
        meta = git / "worktrees" / "wt"
        meta.mkdir(parents=True)
        (meta / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
        (meta / "commondir").write_text("../..\n", encoding="utf-8")
        wt = self.racine / "wt"
        wt.mkdir()
        (wt / ".git").write_text(f"gitdir: {meta}\n", encoding="utf-8")
        self.assertEqual(self.m.commit_git(wt), b)

    def test_inconnu_sans_git(self) -> None:
        self.assertEqual(self.m.commit_git(self.racine), "unknown")
        (self.racine / ".git").mkdir()
        (self.racine / ".git" / "HEAD").write_text("ref: refs/heads/rien\n", encoding="utf-8")
        self.assertEqual(self.m.commit_git(self.racine), "unknown")

    def test_le_depot_donne_son_commit(self) -> None:
        commit = self.m.commit_git(RACINE)
        if (RACINE / ".git").exists():
            self.assertRegex(commit, "^[0-9a-f]{40}$")


class RegleDeMasquageDesResultats(MiniExport):
    def resultat(self) -> tuple[str, Path]:
        r = self.ok("serie", "--maladie", "FHA", "--de", "1", "--a", "2")
        return r["resultat_id"], self.travail / "donnees" / "resultats" / f"{r['resultat_id']}.json"

    def reecrire(self, chemin: Path, changer) -> str:
        """Rewrites a stored result as another rule would have, with a matching identifier."""
        charge = json.loads(chemin.read_text(encoding="utf-8"))
        changer(charge)
        identifiant = charger_outil().identifiant_de(charge)
        (chemin.parent / f"{identifiant}.json").write_text(json.dumps(charge, ensure_ascii=False), encoding="utf-8")
        return identifiant

    def test_regle_enregistree_dans_chaque_resultat(self) -> None:
        identifiant, chemin = self.resultat()
        regle = json.loads(chemin.read_text(encoding="utf-8"))["regle_masquage"]
        self.assertEqual(regle["seuil_deces"], 5)
        self.assertEqual(regle["version"], charger_outil().VERSION_REGLE_MASQUAGE)
        self.ok("verifier", "--ids", identifiant, "--texte", "15 cas")

    def test_resultat_d_une_autre_regle_refuse(self) -> None:
        _, chemin = self.resultat()
        ancien = self.reecrire(chemin, lambda c: c.pop("regle_masquage"))
        autre_seuil = self.reecrire(chemin, lambda c: c["regle_masquage"].update(seuil_deces=3))
        autre_version = self.reecrire(chemin, lambda c: c["regle_masquage"].update(version=1))
        for identifiant in (ancien, autre_seuil, autre_version):
            with self.subTest(identifiant=identifiant):
                self.assertIn("règle de masquage", self.erreur("verifier", "--ids", identifiant, "--texte", "15 cas"))
                self.assertIn("règle de masquage", self.erreur("publier", "--ids", identifiant, "--titre", "x"))

    def test_seuil_de_2_refuse(self) -> None:
        with tempfile.TemporaryDirectory() as t:
            chemin = Path(t) / "limites.json"
            chemin.write_text('{"masquer_deces_sous": 2}', encoding="utf-8")
            m = charger_outil()
            with self.assertRaisesRegex(m.Erreur, "2"):
                m.lire_limites(chemin)


class ConflitsAbsentsOuRetires(MiniExport):
    def test_valeurs_absentes_distinguees_du_texte_retire(self) -> None:
        self.modifier_table("conflits", lambda lignes: lignes + [["BETA", "Beta", "2", "FHA", ""],
                                                                ["BETA", "Beta", "1", "FHA", "texte_retire"]])
        r = self.ok("qualite")
        etats = [(c["cas_en_conflit"], c["etat_valeurs"]) for c in r["resume"]["conflits_a_arbitrer_avec_la_dps"]]
        self.assertEqual(etats, [([100, 104], "numeriques"), (None, "absentes"), (None, "texte_retire")])
        avert = " ".join(r["avertissements"])
        self.assertIn("sans valeurs dans la base", avert)
        self.assertIn("texte retiré", avert)

    def test_valeur_absente_sans_avertissement_de_texte_retire(self) -> None:
        self.modifier_table("conflits", lambda lignes: [lignes[0], ["BETA", "Beta", "2", "FHA", ""]])
        avert = " ".join(self.ok("qualite")["avertissements"])
        self.assertNotIn("texte retiré", avert)
        self.assertIn("sans valeurs", avert)

    def test_etat_conflit(self) -> None:
        f = charger_outil().etat_conflit
        self.assertEqual(f(""), (None, "absentes"))
        self.assertEqual(f("  "), (None, "absentes"))
        self.assertEqual(f("texte_retire"), (None, "texte_retire"))
        self.assertEqual(f("Jean 12"), (None, "texte_retire"))
        self.assertEqual(f("12 / 15"), ([12, 15], "numeriques"))


SOURCES_UNITES = [{"outil": "classement", "lignes": [
    {"zone": "Alpha", "cas": 2015.0, "deces": 312.0, "taux_100k": 13.27, "rang": 3, "variation": -0.032},
    {"zone": "Beta", "cas": 4.058, "deces": None, "deces_masque": True, "semaine": 3},
    {"zone": "Gamma", "cas": 2500000.0, "taux_100k": 45.9, "deces": None, "deces_min": 8, "deces_max": 11}],
    "regle_masquage": {"version": 2, "seuil_deces": 5},
    "avertissements": ["Valeur 12,000 dans un texte ; entre 1 et 4 décès (moins de 5 décès)."]}]


class VerificationDesChiffresRegles(unittest.TestCase):
    """Each reading rule of the figure check: written text, expected verdict."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.m = charger_outil()

    def verdict(self, texte: str) -> dict:
        return self.m.verifier_chiffres(texte, SOURCES_UNITES)

    def assertTrouve(self, texte: str) -> None:
        c = self.verdict(texte)
        self.assertTrue(c["tous_verifies"], (texte, c))
        self.assertGreaterEqual(c["chiffres_controles"], 1, texte)

    def assertNonVerifie(self, texte: str, ecrit: str) -> None:
        self.assertIn(ecrit, self.verdict(texte)["non_verifies"], texte)

    def test_decimales_avant_les_lettres_et_echelles(self) -> None:
        self.assertTrouve("45.9pp")
        self.assertTrouve("2.5M de cas")
        self.assertTrouve("2,5 M")
        self.assertTrouve("2,5 millions")
        self.assertNonVerifie("1.2bn", "1.2bn")
        self.assertNonVerifie("45.8pp", "45.8")

    def test_groupes_de_milliers(self) -> None:
        c = self.verdict("En 2022 312 décès.")
        self.assertEqual((c["chiffres_controles"], c["chiffres_non_controles"], c["tous_verifies"]), (1, 1, True))
        for texte in ("2 015 cas", "2,015 cases", "2\u00a0015 cas"):
            self.assertTrouve(texte)
        self.assertNonVerifie("12 345 678 cas", "12 345 678")

    def test_lecture_ambigue_en_milliers_d_abord(self) -> None:
        # 4,058 as a decimal is held by a source with 3 decimals; 12,000 as 12 is not (no source has 12.000).
        self.assertTrouve("4,058")
        self.assertTrouve("4.058")
        self.assertNonVerifie("13,270", "13,270")
        self.assertNonVerifie("45,900", "45,900")
        self.assertTrouve("12,000")
        self.assertNonVerifie("12 décès", "12")

    def test_petits_nombres_avec_unite_controles(self) -> None:
        c = self.verdict("3 décès dans la zone.")
        self.assertEqual(c["chiffres_controles"], 1)
        self.assertEqual(c["non_verifies"], ["3"], "The week number 3 is not a count.")
        self.assertFalse(c["tous_verifies"])
        self.assertTrouve("entre 8 et 11 décès")
        self.assertTrouve("moins de 5 décès (valeur masquée)")
        self.assertNonVerifie("7 %", "7 %")
        c = self.verdict("3 zones sur 12, au rang 3")
        self.assertEqual((c["chiffres_controles"], c["chiffres_non_controles"]), (0, 3))

    def test_annees(self) -> None:
        c = self.verdict("en 2015 et 2026")
        self.assertEqual((c["chiffres_controles"], c["chiffres_non_controles"]), (0, 2))
        self.assertTrouve("2015 cas")
        self.assertNonVerifie("2026 cas", "2026")
        self.assertNonVerifie("2 010 ménages", "2 010")
        self.assertNonVerifie("2,015 %", "2,015 %")

    def test_signe(self) -> None:
        self.assertTrouve("une baisse de -3,2 %")
        self.assertTrouve("une baisse de 3,2 %")
        self.assertNonVerifie("-312 décès", "-312")
        self.assertNonVerifie("\u221245,9", "\u221245,9")
        self.assertTrouve("de 312-2015 cas")  # A hyphen inside a range is not a sign.

    def test_unite_du_chiffre(self) -> None:
        self.assertNonVerifie("13 décès", "13")
        self.assertTrouve("taux de 13")
        self.assertTrouve("312 décès")
        self.assertNonVerifie("312 %", "312 %")
        self.assertNonVerifie("13 %", "13 %")
        self.assertTrouve("3,2 %")

    def test_bilan_compte_les_chiffres_non_controles(self) -> None:
        c = self.verdict("312 décès dans 3 zones en 2022.")
        self.assertEqual((c["chiffres_controles"], c["chiffres_non_controles"]), (1, 2))
        self.assertIn("2 chiffre(s) non contrôlé(s)", c["bilan"])
        self.assertIn("Les 1 chiffre(s) contrôlé(s) sont trouvés", c["bilan"])
        c = self.verdict("313 décès dans 3 zones.")
        self.assertIn("1 chiffre(s) non trouvé(s) sur 1", c["bilan"])
        self.assertIn("1 chiffre(s) non contrôlé(s)", c["bilan"])


SOURCES_SENS = [{"outil": "serie", "lignes": [
    {"semaine": 1, "cas": 300.0, "deces": None, "deces_min": 9, "deces_max": 15, "deces_cellules_masquees": 2},
    {"semaine": 2, "cas": 330.0, "deces": 14.0}, {"semaine": 2, "cas": 1200000.0}, {"semaine": 3, "cas": 900000.0}],
    "resume": {"confirmes_sur_suspects_toutes_zones": 0.5412, "confirmes_sur_suspects_hors_ruptures": 0.5953}}]


class VerificationDuSens(unittest.TestCase):
    """Direction of an explicit change between two figures of one sentence: flagged only when clearly wrong."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.m = charger_outil()

    def verdict(self, texte: str) -> dict:
        return self.m.verifier_chiffres(texte, SOURCES_SENS)

    def assertContredit(self, texte: str, de: str, a: str, sens_ecrit: str, sens_des_chiffres: str) -> None:
        c = self.verdict(texte)
        self.assertEqual([(x["de"], x["a"], x["sens_ecrit"], x["sens_des_chiffres"]) for x in c["direction_mismatch"]],
                         [(de, a, sens_ecrit, sens_des_chiffres)], texte)
        self.assertFalse(c["sens_coherent"])
        self.assertEqual(c["changements_controles"], 1)
        self.assertIn("direction_mismatch", c["bilan"])

    def assertCoherent(self, texte: str) -> None:
        c = self.verdict(texte)
        self.assertEqual(c["direction_mismatch"], [], texte)
        self.assertEqual((c["changements_controles"], c["changements_non_controles"]), (1, 0), texte)
        self.assertIn("cohérent", c["bilan"])

    def assertNonControle(self, texte: str, compte: bool = True) -> None:
        c = self.verdict(texte)
        self.assertEqual(c["direction_mismatch"], [], texte)
        self.assertTrue(c["sens_coherent"])
        self.assertEqual(c["changements_controles"], 0, texte)
        self.assertEqual(c["changements_non_controles"], 1 if compte else 0, texte)

    def test_vrais_positifs_en_francais(self) -> None:
        self.assertContredit("Les cas d'IRA sont passés de 300 à 330 en semaine 2, en baisse.", "300", "330", "baisse", "hausse")
        self.assertContredit("Les cas ont diminué, de 300 cas en semaine 1 à 330 en semaine 2.", "300", "330", "baisse", "hausse")
        self.assertContredit("Hausse des cas : de 330 à 300.", "330", "300", "hausse", "baisse")
        self.assertContredit("La part confirmée a reculé, passant de 54,12 % à 59,53 %.", "54,12 %", "59,53 %", "baisse", "hausse")
        self.assertContredit("Les cas ont progressé : 1,2 M → 900 k.", "1,2 M", "900 k", "hausse", "baisse")

    def test_vrais_positifs_en_anglais(self) -> None:
        self.assertContredit("IRA cases fell from 300 to 330.", "300", "330", "baisse", "hausse")
        self.assertContredit("Cases rose from 330 in week 2 to 300 in week 3.", "330", "300", "hausse", "baisse")
        self.assertContredit("Cases went up: 330 -> 300.", "330", "300", "hausse", "baisse")
        self.assertContredit("The confirmed share dropped from 54.12% to 59.53%.", "54.12%", "59.53%", "baisse", "hausse")

    def test_chiffres_egaux(self) -> None:
        self.assertContredit("Les cas sont passés de 330 à 330, en hausse.", "330", "330", "hausse", "egal")

    def test_vrais_negatifs(self) -> None:
        for texte in ("Les cas d'IRA sont passés de 300 à 330, soit une hausse.", "IRA cases rose from 300 in week 1 to 330 in week 2.",
                      "Cases dropped: 330 → 300.", "La part confirmée est passée de 54,12 % à 59,53 %, en hausse.",
                      "Les cas ont augmenté, passant de 300 en semaine 1 à 330 en semaine 2."):
            with self.subTest(texte=texte):
                self.assertCoherent(texte)

    def test_sans_mot_de_sens_rien_n_est_controle(self) -> None:
        c = self.verdict("Les cas sont passés de 300 à 330.")
        self.assertEqual((c["changements_controles"], c["changements_non_controles"], c["direction_mismatch"]), (0, 0, []))
        self.assertNotIn("Sens", c["bilan"])

    def test_cas_prudents_non_controles(self) -> None:
        for texte in ("Les cas sont passés de 300 à 330 puis à 300, en baisse.",  # three figures chained
                      "Cases went 300 → 330 → 300, down overall.",
                      "Les cas ont baissé puis augmenté : de 300 à 330.",  # both directions
                      "Les cas n'ont pas baissé : de 300 à 330.",  # negation
                      "Cases did not fall from 300 to 330.",
                      "Une baisse de 330 à 300 cas selon les zones.",  # size of the change, not its ends
                      "Les cas ont baissé de 330 à 300.",  # same reading possible: not checked
                      "Les cas sont passés de 1,2 million à 900 000, en hausse.",  # scale written on one figure only
                      "Les cas sont passés de 300 à 331, en baisse.",  # a figure not found
                      "Les cas sont passés de 300 à 330 et de 330 à 300, en baisse."):  # two changes
            with self.subTest(texte=texte):
                self.assertNonControle(texte)

    def test_fourchettes_de_deces_masques_jamais_signalees(self) -> None:
        # The low and high of a stored range are a range, not a change, even with a direction word nearby.
        self.assertNonControle("De 9 décès à 15 décès sur la période, en baisse par rapport à la semaine précédente.")
        self.assertNonControle("Entre 9 et 15 décès (fourchette : valeurs masquées), en baisse.", compte=False)
        self.assertNonControle("Les décès, de 9 à 15 décès (fourchette), sont en baisse.", compte=False)
        self.assertEqual(self.verdict("Entre 9 et 15 décès, en hausse.")["direction_mismatch"], [])

    def test_annees_et_semaines_ne_sont_pas_des_chiffres_de_changement(self) -> None:
        for texte in ("De 2025 à 2026, les cas ont baissé.", "De S1 à S3, les cas ont baissé.",
                      "From week 1 to week 3, cases fell."):
            with self.subTest(texte=texte):
                self.assertNonControle(texte, compte=False)

    def test_virgule_decimale_et_point_decimal(self) -> None:
        self.assertContredit("La part est passée de 59,53 % à 54,12 %, en hausse.", "59,53 %", "54,12 %", "hausse", "baisse")
        self.assertCoherent("The share fell from 59.53 % to 54.12 %.")

    def test_une_phrase_par_controle(self) -> None:
        # The direction word of another sentence does not apply.
        c = self.verdict("Les cas sont passés de 300 à 330. La semaine précédente, ils étaient en baisse.")
        self.assertEqual((c["changements_controles"], c["direction_mismatch"]), (0, []))

    def test_unite_non_controlee_comptee(self) -> None:
        c = self.verdict("300 cas en semaine 1, puis 330 ; part de 54,12 %.")
        self.assertTrue(c["tous_verifies"], c)
        self.assertEqual(c["chiffres_unite_non_controlee"], 1, "330 is found, but no unit is written.")
        self.assertEqual(self.verdict("300 cas, 330 cas")["chiffres_unite_non_controlee"], 0)

    def test_pour_cent_et_points(self) -> None:
        self.assertTrue(self.verdict("54,12 pour cent")["tous_verifies"])
        self.assertTrue(self.verdict("54.12 percent")["tous_verifies"])
        self.assertFalse(self.verdict("300 pour cent")["tous_verifies"], "A count is not a percentage.")
        self.assertFalse(self.verdict("330 points")["tous_verifies"], "A count is not a number of points.")
        self.assertTrue(self.verdict("54,12 points")["tous_verifies"], "Points may be a share times 100.")
        self.assertEqual(self.verdict("330 points")["non_verifies"], ["330"])

    def test_commande_verifier_sur_le_mini_export(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            donnees = Path(temp) / "donnees" / "synthetic"
            ecrire_mini_export(donnees)
            env = {**os.environ, "ITURI_DONNEES": str(donnees), "ITURI_SORTIES": str(Path(temp) / "sorties"),
                   "ITURI_ACCORD": str(Path(temp) / "sans_accord.json")}

            def lancer(*args: str) -> dict:
                p = subprocess.run([sys.executable, str(OUTIL), *args], capture_output=True, encoding="utf-8", env=env)
                return json.loads(p.stdout)

            ira = lancer("serie", "--maladie", "IRA", "--de", "1", "--a", "2")["resultat_id"]
            fha = lancer("serie", "--maladie", "FHA", "--de", "2", "--a", "2")["resultat_id"]
            v = lancer("verifier", "--ids", ira, "--texte", "Les cas d'IRA sont passés de 300 à 330, en baisse.")
            self.assertEqual(len(v["direction_mismatch"]), 1)
            self.assertFalse(v["sens_coherent"])
            self.assertIn("direction_mismatch", v["note"])
            v = lancer("verifier", "--ids", ira, "--texte", "Les cas d'IRA sont passés de 300 à 330, en hausse.")
            self.assertEqual((v["direction_mismatch"], v["changements_controles"]), ([], 1))
            # The province death total of week 2 includes a masked value: given as a range, never flagged.
            v = lancer("verifier", "--ids", fha, "--texte", "De 8 décès à 11 décès en semaine 2, en baisse.")
            self.assertEqual((v["direction_mismatch"], v["changements_non_controles"]), ([], 1))
            self.assertTrue(v["tous_verifies"])


class CompetenceEtReglages(unittest.TestCase):
    def test_le_mode_usage_autorise_verifier(self) -> None:
        reglages = json.loads((RACINE / ".claude" / "usage-settings.json").read_text(encoding="utf-8"))
        commande = "python .claude/skills/ituri-surveillance/scripts/ituri.py verifier --ids r-0123456789ab --texte 'x'"
        regles = [re.fullmatch(r"Bash\((.*)\)", r).group(1) for r in reglages["permissions"]["allow"] if r.startswith("Bash(")]
        self.assertTrue(any(fnmatch.fnmatchcase(commande, r) for r in regles))

    def test_la_competence_demande_la_verification(self) -> None:
        skill = (RACINE / ".claude" / "skills" / "ituri-surveillance" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("verifier --ids", skill)
        self.assertIn("non_verifies", skill)
        self.assertIn("deces_masque", skill)
        self.assertIn("direction_mismatch", skill)

    def test_regles_de_reponse(self) -> None:
        skill = (RACINE / ".claude" / "skills" / "ituri-surveillance" / "SKILL.md").read_text(encoding="utf-8")
        # Audit B9: French or English only, never the language of any question.
        self.assertIn("en français ou en anglais seulement", skill)
        self.assertNotIn("dans la langue de la question", skill)
        for regle in ("D'abord la réponse", "ce qu'il compte, où et quand", "intervalle de confiance",
                      "complétude du rapportage", "hypothèse", "nomme ce qui manque", "recommandation de politique",
                      "`provenance`"):
            self.assertIn(regle, skill)
        self.assertNotRegex(skill, "[\u2013\u2014]")


if __name__ == "__main__":
    unittest.main()
