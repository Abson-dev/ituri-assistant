"""Tests that run without the R export, so CI exercises them: a small invented export is written to a temporary
folder, and the pure functions are called directly. No API key or model call:
    python -m unittest discover -s tests -v
"""

from __future__ import annotations

import csv
import fnmatch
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


def ecrire_mini_export(dossier: Path) -> None:
    """Two invented zones, two weeks, two diseases, with the columns the R export writes."""
    dossier.mkdir(parents=True)
    zones = [("ALPHA", "Alpha", 10000), ("BETA", "Beta", 20000)]
    catalogue = {
        "synthetique": True,
        "source": {"fichier": "mini.xlsx", "sha256": "0123456789ab" + "0" * 52},
        "semaine_max": 2, "semaine_declaration": 2, "origine_semaine1": "2026-01-05",
        "zones": [{"code": c, "nom": n, "population": p} for c, n, p in zones],
        "maladies": [{"code": "FHA", "nom": "Fièvres hémorragiques aiguës", "lignes_dans_la_base": True},
                     {"code": "IRA", "nom": "Infections respiratoires aiguës", "lignes_dans_la_base": True}],
        "seuils_alerte": {"rougeole": "Seuil inventé", "meningite": "Seuil inventé"},
        "tables": ["observations", "rapportage", "ruptures", "positivite", "evolutions", "alertes", "journal", "conflits"],
    }
    (dossier / "catalogue.json").write_text(json.dumps(catalogue, ensure_ascii=False), encoding="utf-8")
    pop = {c: p for c, _, p in zones}
    nom = {c: n for c, n, _ in zones}
    # FHA deaths: 3 (masked), 0 (a true zero, shown), 7 (shown), 1 (masked). Province: 3 then 8.
    obs = [("ALPHA", 1, "FHA", 6, 3), ("BETA", 1, "FHA", 9, 0), ("ALPHA", 2, "FHA", 10, 7), ("BETA", 2, "FHA", 4, 1),
           ("ALPHA", 1, "IRA", 100, 0), ("BETA", 1, "IRA", 200, 0), ("ALPHA", 2, "IRA", 120, 0), ("BETA", 2, "IRA", 210, 0)]
    ecrire_table(dossier, "observations", ["zs", "zone", "semaine", "date", "maladie", "libelle", "cas", "deces", "pop"],
                 [[z, nom[z], s, f"2026-01-{5 + 7 * (s - 1):02d}", m, m, c, d, pop[z]] for z, s, m, c, d in obs])
    ecrire_table(dossier, "rapportage", ["semaine_ref", "zs", "zone", "a_rapporte", "sem_rapportees", "couverture", "couverture_4s", "manquantes_4s"],
                 [[s, z, nom[z], "TRUE", s, 1, 1, ""] for s in (1, 2) for z in pop])
    ecrire_table(dossier, "ruptures", ["semaine_ref", "zs", "zone", "positivite_base", "conf_egal_susp", "debut_rupture"],
                 [[s, z, nom[z], 0.6, "FALSE", ""] for s in (1, 2) for z in pop])
    ecrire_table(dossier, "positivite", ["semaine_ref", "semaine", "brute", "corrigee", "zones_valides"],
                 [[1, 1, 0.5, 0.55, 2], [2, 2, 0.5412, 0.5953, 2]])
    ecrire_table(dossier, "evolutions", ["semaine_ref", "maladie", "cas_province", "variation", "cas_base_comparable",
                                         "zones_comparables", "zones_comparables_avec_ligne"],
                 [[1, "FHA", 15, "", 0, 0, 0], [1, "IRA", 300, "", 0, 0, 0],
                  [2, "FHA", 14, -0.0667, 15, 2, 2], [2, "IRA", 330, 0.1, 300, 2, 2]])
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

    def test_totaux_province_inchanges(self) -> None:
        lignes = self.ok("serie", "--maladie", "FHA", "--de", "1", "--a", "2")["lignes"]
        self.assertEqual([x["deces"] for x in lignes], [3, 8])
        self.assertTrue(all("deces_masque" not in x for x in lignes))
        m = {x["code"]: x for x in self.ok("situation", "--semaine", "2")["lignes"]}
        self.assertEqual(m["FHA"]["deces_semaine"], 8)
        self.assertEqual(m["FHA"]["cumul_deces"], 11)

    def test_classement_masque_les_petits_deces_de_zone(self) -> None:
        r = self.ok("classement", "--maladie", "FHA", "--de", "1", "--a", "2", "--top", "2")
        m = {x["code_zone"]: x for x in r["lignes"]}
        self.assertEqual(m["ALPHA"]["deces"], 10)
        self.assertFalse(m["ALPHA"]["deces_masque"])
        self.assertIsNone(m["BETA"]["deces"])
        self.assertTrue(m["BETA"]["deces_masque"])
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


if __name__ == "__main__":
    unittest.main()
