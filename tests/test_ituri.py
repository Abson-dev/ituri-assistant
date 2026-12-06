"""Tests for the surveillance tools. No API key or model call: run with
    python -m unittest discover -s tests -v
"""

from __future__ import annotations

import csv
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
OUTIL = RACINE / ".claude" / "skills" / "ituri-surveillance" / "scripts" / "ituri.py"
DONNEES = RACINE / "data" / "synthetic"
SHA_REFERENCE = "e39b29d34a6f"


def contient(ligne: dict, nom: str, valeur: float) -> bool:
    """The exact value, or a range that holds it when the total includes masked counts."""
    if ligne[nom] is not None:
        return ligne[nom] == valeur
    return ligne[f"{nom}_min"] <= valeur <= ligne[f"{nom}_max"]


@unittest.skipUnless((DONNEES / "catalogue.json").is_file(), "Run export/exporter.R first.")
class Outils(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.temp = tempfile.TemporaryDirectory()
        cls.travail = Path(cls.temp.name)
        cls.donnees = cls.travail / "donnees" / "synthetic"
        shutil.copytree(DONNEES, cls.donnees)
        cls.sorties = cls.travail / "sorties"

    @classmethod
    def tearDownClass(cls) -> None:
        cls.temp.cleanup()

    def lancer(self, *args: str, donnees: Path | None = None, accord: Path | None = None) -> tuple[int, dict]:
        env = {**os.environ, "ITURI_DONNEES": str(donnees or self.donnees), "ITURI_SORTIES": str(self.sorties),
               "ITURI_ACCORD": str(accord or self.travail / "sans_accord.json")}
        p = subprocess.run([sys.executable, str(OUTIL), *args], capture_output=True, encoding="utf-8", env=env)
        self.assertEqual(p.stderr, "")
        return p.returncode, json.loads(p.stdout)

    def ok(self, *args: str) -> dict:
        code, r = self.lancer(*args)
        self.assertEqual(code, 0, r)
        return r

    def erreur(self, *args: str, donnees: Path | None = None, accord: Path | None = None) -> str:
        code, r = self.lancer(*args, donnees=donnees, accord=accord)
        self.assertEqual(code, 2, r)
        self.assertFalse(r["ok"])
        return r["erreur"]

    def test_source_toujours_synthetique(self) -> None:
        for args in (["catalogue"], ["situation"], ["qualite"], ["serie", "--maladie", "IRA"]):
            self.assertTrue(self.ok(*args)["source"]["synthetique"])

    def test_refuse_un_export_non_synthetique(self) -> None:
        with tempfile.TemporaryDirectory() as t:
            autre = Path(t) / "x"
            shutil.copytree(self.donnees, autre)
            cat = json.loads((autre / "catalogue.json").read_text(encoding="utf-8"))
            cat["synthetique"] = False
            (autre / "catalogue.json").write_text(json.dumps(cat), encoding="utf-8")
            self.assertIn("Refus", self.erreur("catalogue", donnees=autre))
            del cat["synthetique"]
            (autre / "catalogue.json").write_text(json.dumps(cat), encoding="utf-8")
            self.assertIn("Refus", self.erreur("situation", donnees=autre))

    def test_verrou_de_l_accord(self) -> None:
        with tempfile.TemporaryDirectory() as t:
            autre = Path(t) / "x"
            shutil.copytree(self.donnees, autre)
            cat = json.loads((autre / "catalogue.json").read_text(encoding="utf-8"))
            cat["synthetique"] = False
            (autre / "catalogue.json").write_text(json.dumps(cat), encoding="utf-8")
            chemin = Path(t) / "accord.json"
            auj = dt.date.today()
            valide = {
                "accorde_par": "Test", "date_accord": (auj - dt.timedelta(days=1)).isoformat(),
                "echeance": (auj + dt.timedelta(days=1)).isoformat(), "personnes_autorisees": ["Test"],
                "couvre_envoi_a_anthropic_avec_abonnement": True, "reglage_entrainement_desactive": True, "exclusions": "",
                "reference": "Accord test", "empreinte_document_signe": "a" * 64,
            }
            ecrire = lambda a: chemin.write_text(json.dumps(a), encoding="utf-8")
            ecrire(valide)
            code, r = self.lancer("situation", donnees=autre, accord=chemin)
            self.assertEqual(code, 0, r)
            self.assertFalse(r["source"]["synthetique"])
            cas_refuses = [
                {"couvre_envoi_a_anthropic_avec_abonnement": False},
                {"reglage_entrainement_desactive": False},
                {"couvre_envoi_a_anthropic_avec_abonnement": "true"},
                {"accorde_par": " "},
                {"personnes_autorisees": []},
                {"exclusions": "faibles effectifs"},
                {"echeance": (auj - dt.timedelta(days=1)).isoformat()},
                {"date_accord": (auj + dt.timedelta(days=1)).isoformat()},
                {"date_accord": "AAAA-MM-JJ"},
                {"reference": ""},
                {"empreinte_document_signe": "abc"},
                {"chemin_document_signe": str(Path(t) / "absent.pdf")},
            ]
            for changement in cas_refuses:
                ecrire({**valide, **changement})
                self.assertIn("Refus", self.erreur("situation", donnees=autre, accord=chemin), changement)
            chemin.write_text("pas du json", encoding="utf-8")
            self.assertIn("Refus", self.erreur("catalogue", donnees=autre, accord=chemin))
            ecrire(valide)
            code, r = self.lancer("serie", "--maladie", "IRA", "--de", "43", "--a", "43", donnees=autre, accord=chemin)
            code, p = self.lancer("publier", "--ids", r["resultat_id"], "--titre", "t", donnees=autre, accord=chemin)
            self.assertEqual(code, 0, p)
            self.assertIn("DONNÉES RÉELLES", Path(p["fichiers"][0]).read_text(encoding="utf-8"))

    def test_chiffres_du_tableau_de_bord_s43(self) -> None:
        r = self.ok("situation", "--semaine", "43")
        if not r["source"]["sha256"].startswith(SHA_REFERENCE):
            self.skipTest("Synthetic base changed.")
        m = {l["code"]: l for l in r["lignes"]}
        self.assertEqual(m["PALUDISME SUSP"]["cas_semaine"], 24992)
        self.assertEqual(round(100 * m["PALUDISME SUSP"]["variation_zones_comparables"], 1), 0.4)
        self.assertEqual(m["IRA"]["cas_semaine"], 7084)
        self.assertEqual(round(100 * m["IRA"]["variation_zones_comparables"], 1), 5.8)
        self.assertEqual(m["FHA"]["cas_semaine"], 54)
        # Exact on the dashboard; here exact only if no zone of the week has a masked count, otherwise a range.
        self.assertTrue(contient(m["FHA"], "deces_semaine", 11), m["FHA"])
        self.assertEqual(m["FHA"]["cumul_cas"], 1133)
        self.assertEqual(m["PALUDISME SUSP"]["cumul_cas"], 1111656)
        s = r["resume"]
        self.assertEqual(s["zones_rapportees"], 35)
        self.assertEqual(s["zones_absentes"], ["Nyarambe"])
        self.assertEqual(round(100 * s["confirmes_sur_suspects_hors_ruptures"], 1), 59.5)
        self.assertEqual(round(100 * s["confirmes_sur_suspects_toutes_zones"], 1), 54.1)
        self.assertEqual({z["zone"] for z in s["zones_en_rupture"]}, {"Bambu", "Komanda", "Mongbwalu"})

    def test_zones_comparables_sans_les_ruptures(self) -> None:
        m = {l["code"]: l for l in self.ok("situation", "--semaine", "43")["lignes"]}
        conf = m["PALUDISME CONF"]
        self.assertEqual(conf["zones_comparables"], 32)
        self.assertLessEqual(conf["zones_comparables_avec_ligne"], 29)

    def test_variation_masquee_sous_le_seuil(self) -> None:
        m = {l["code"]: l for l in self.ok("situation", "--semaine", "43")["lignes"]}
        self.assertIsNone(m["ROUGEOLE"]["variation_zones_comparables"])

    def test_zone_absente_n_est_pas_un_zero(self) -> None:
        r = self.ok("serie", "--maladie", "IRA", "--zone", "NYARAMBE", "--de", "43", "--a", "43")
        l = r["lignes"][0]
        self.assertIsNone(l["cas"])
        self.assertEqual(l["statut"], "zone_n_a_pas_rapporte")
        self.assertTrue(any("zéro confirmé" in a for a in r["avertissements"]))

    def test_semaine_sans_ligne_en_province_n_est_pas_un_zero(self) -> None:
        r = self.ok("serie", "--maladie", "FHA", "--de", "19", "--a", "20")
        sans, avec = r["lignes"]
        self.assertIsNone(sans["cas"])
        self.assertIsNone(sans["deces"])
        self.assertIsNone(sans["taux_100k"])
        self.assertEqual(sans["zones_avec_ligne"], 0)
        self.assertEqual(sans["statut"], "aucune_ligne_dans_la_base")
        self.assertIsNotNone(avec["cas"])
        self.assertTrue(any("zéro confirmé" in a for a in r["avertissements"]))

    def test_semaine_sans_ligne_dans_la_situation_n_est_pas_un_zero(self) -> None:
        r = self.ok("situation", "--semaine", "43")
        m = {l["code"]: l for l in r["lignes"]}
        self.assertEqual(m["DIARR SANGLANTE"]["zones_avec_ligne"], 0)
        self.assertIsNone(m["DIARR SANGLANTE"]["cas_semaine"])
        self.assertIsNone(m["DIARR SANGLANTE"]["deces_semaine"])
        self.assertGreater(m["DIARR SANGLANTE"]["cumul_cas"], 0)
        self.assertTrue(any("zéro confirmé" in a for a in r["avertissements"]))

    def test_vrai_zero_reste_un_zero(self) -> None:
        with (self.donnees / "observations.csv").open(encoding="utf-8", newline="") as flux:
            zero = next((l for l in csv.DictReader(flux) if float(l["cas"]) == 0), None)
        if zero is None:
            self.skipTest("No recorded zero in this export.")
        s = zero["semaine"]
        r = self.ok("serie", "--maladie", zero["maladie"], "--zone", zero["zs"], "--de", s, "--a", s)
        self.assertEqual(r["lignes"][0]["cas"], 0)
        self.assertEqual(r["lignes"][0]["statut"], "ligne_presente")

    def test_maladie_suivie_sans_ligne_reste_connue(self) -> None:
        m = {x["code"]: x for x in self.ok("catalogue")["maladies"]}
        self.assertFalse(m["CHOLERA"]["lignes_dans_la_base"])
        self.assertTrue(m["IRA"]["lignes_dans_la_base"])
        r = self.ok("serie", "--maladie", "CHOLERA", "--de", "43", "--a", "43")
        self.assertIsNone(r["lignes"][0]["cas"])
        self.assertEqual(r["lignes"][0]["statut"], "aucune_ligne_dans_la_base")
        z = self.ok("serie", "--maladie", "cholera", "--zone", "BUNIA", "--de", "43", "--a", "43")
        self.assertIsNone(z["lignes"][0]["cas"])
        self.assertIn("Choléra", self.ok("situation")["resume"]["maladies_suivies_sans_aucune_ligne"])
        self.assertEqual(self.ok("classement", "--maladie", "CHOLERA")["lignes"], [])

    def test_plusieurs_zones_sous_les_deux_formes(self) -> None:
        a = self.ok("serie", "--maladie", "IRA", "--zone", "BUNIA", "RWAMPARA", "--de", "43", "--a", "43")
        b = self.ok("serie", "--maladie", "IRA", "--zone", "BUNIA", "--zone", "RWAMPARA", "--de", "43", "--a", "43")
        self.assertEqual(a["filtres"]["zones"], ["BUNIA", "RWAMPARA"])
        self.assertEqual(a["lignes"], b["lignes"])

    def test_seuils_et_conflits_explicites(self) -> None:
        self.assertIn("DPS", self.ok("catalogue")["seuils_alerte"]["meningite"])
        self.assertIn("rougeole", self.ok("situation")["resume"]["seuils_alerte"])
        conflits = self.ok("qualite")["resume"]["conflits_a_arbitrer_avec_la_dps"]
        self.assertEqual(len(conflits), 5)
        for c in conflits:
            self.assertNotIn("valeurs", c)
            self.assertGreaterEqual(len(c["cas_en_conflit"]), 2, c)

    def test_petits_deces_masques_par_zone_et_province_en_fourchette(self) -> None:
        with (self.donnees / "observations.csv").open(encoding="utf-8", newline="") as flux:
            obs = list(csv.DictReader(flux))
        petit = next((x for x in obs if 1 <= float(x["deces"]) <= 4), None)
        if petit is None:
            self.skipTest("No zone-week with 1 to 4 deaths in this export.")
        s = petit["semaine"]
        ligne = self.ok("serie", "--maladie", petit["maladie"], "--zone", petit["zs"], "--de", s, "--a", s)["lignes"][0]
        self.assertIsNone(ligne["deces"])
        self.assertTrue(ligne["deces_masque"])
        self.assertEqual(ligne["cas"], float(petit["cas"]))
        province = self.ok("serie", "--maladie", petit["maladie"], "--de", s, "--a", s)["lignes"][0]
        attendu = sum(float(x["deces"]) for x in obs if x["maladie"] == petit["maladie"] and x["semaine"] == s)
        self.assertIsNone(province["deces"])
        self.assertGreaterEqual(province["deces_cellules_masquees"], 1)
        self.assertTrue(contient(province, "deces", attendu), province)

    def test_verifier_les_chiffres_du_tableau_de_bord_s43(self) -> None:
        r = self.ok("situation", "--semaine", "43")
        if not r["source"]["sha256"].startswith(SHA_REFERENCE):
            self.skipTest("Synthetic base changed.")
        texte = ("24 992 cas de paludisme suspect et 7 084 IRA en S43 ; confirmés sur suspects 54,1 % toutes zones, "
                 "59,5 % hors ruptures ; 31 337 cas ailleurs.")
        v = self.ok("verifier", "--ids", r["resultat_id"], "--texte", texte)
        self.assertEqual(v["non_verifies"], ["31 337"])
        self.assertEqual(v["chiffres_controles"], 5)

    def test_province_partielle_signalee(self) -> None:
        r = self.ok("serie", "--maladie", "IRA", "--de", "43", "--a", "43")
        self.assertEqual(r["lignes"][0]["zones_rapportees"], 35)
        self.assertTrue(any("S43 (35/36)" in a for a in r["avertissements"]))

    def test_rupture_signalee_pour_les_confirmes(self) -> None:
        r = self.ok("serie", "--maladie", "PALUDISME CONF", "--zone", "MONGBWALU", "--de", "40", "--a", "43")
        self.assertTrue(any("Mongbwalu" in a for a in r["avertissements"]))
        r = self.ok("serie", "--maladie", "PALUDISME SUSP", "--zone", "MONGBWALU", "--de", "40", "--a", "43")
        self.assertFalse(any("interrompue" in a for a in r["avertissements"]))

    def test_noms_sans_accent_ni_casse(self) -> None:
        r = self.ok("serie", "--maladie", "fievre typhoide", "--zone", "nia-nia", "--de", "1", "--a", "2")
        self.assertEqual(r["filtres"]["maladie"], "FIEVRE TYPHOIDE")
        self.assertEqual(r["filtres"]["zones"], ["NIA-NIA"])

    def test_erreurs_corrigeables(self) -> None:
        self.assertIn("MONGBWALU", self.erreur("serie", "--maladie", "IRA", "--zone", "Mongbwal"))
        self.assertIn("PALUDISME", self.erreur("serie", "--maladie", "paludisme"))
        self.assertIn("S1 à S43", self.erreur("situation", "--semaine", "99"))
        self.assertIn("S1 à S43", self.erreur("situation", "--semaine", "0"))
        self.assertIn("Période invalide", self.erreur("serie", "--maladie", "IRA", "--de", "10", "--a", "5"))
        self.assertIn("top", self.erreur("classement", "--maladie", "IRA", "--top", "0"))

    def test_limite_de_lignes(self) -> None:
        zones = [z["code"] for z in self.ok("catalogue")["zones"]]
        args = ["serie", "--maladie", "IRA"]
        for z in zones:
            args += ["--zone", z]
        self.assertIn("trop large", self.erreur(*args))

    def test_classement_ordonne(self) -> None:
        l = self.ok("classement", "--maladie", "IRA", "--de", "40", "--a", "43", "--top", "5")["lignes"]
        self.assertEqual(len(l), 5)
        self.assertEqual([x["rang"] for x in l], [1, 2, 3, 4, 5])
        self.assertEqual(l, sorted(l, key=lambda x: -x["cas"]))
        t = self.ok("classement", "--maladie", "IRA", "--de", "40", "--a", "43", "--mesure", "taux", "--top", "5")["lignes"]
        self.assertEqual(t, sorted(t, key=lambda x: -x["taux_100k"]))

    def test_publier_ecrit_les_sources(self) -> None:
        r = self.ok("serie", "--maladie", "IRA", "--de", "40", "--a", "43")
        p = self.ok("publier", "--ids", r["resultat_id"], "--titre", "IRA : province")
        md = Path(p["fichiers"][0]).read_text(encoding="utf-8")
        self.assertIn("DONNÉES SYNTHÉTIQUES", md)
        self.assertIn(r["source"]["sha256"][:12], md)
        self.assertEqual(len(Path(p["fichiers"][1]).read_text(encoding="utf-8-sig").splitlines()), 5)

    def test_publier_refuse_un_resultat_inconnu_ou_invente(self) -> None:
        self.assertIn("inconnu", self.erreur("publier", "--ids", "r-000000000000", "--titre", "x"))
        self.assertIn("invalide", self.erreur("publier", "--ids", "../../secret", "--titre", "x"))

    def test_publier_refuse_un_resultat_modifie(self) -> None:
        r = self.ok("serie", "--maladie", "IRA", "--de", "40", "--a", "41")
        chemin = self.travail / "donnees" / "resultats" / f"{r['resultat_id']}.json"
        charge = json.loads(chemin.read_text(encoding="utf-8"))
        charge["lignes"][0] = {**charge["lignes"][0], "cas": 999999}
        chemin.write_text(json.dumps(charge, ensure_ascii=False), encoding="utf-8")
        self.assertIn("modifié", self.erreur("publier", "--ids", r["resultat_id"], "--titre", "x"))

    def test_titre_ne_sort_pas_du_dossier(self) -> None:
        r = self.ok("serie", "--maladie", "IRA", "--de", "40", "--a", "41")
        p = self.ok("publier", "--ids", r["resultat_id"], "--titre", "../../hors du dossier")
        for f in p["fichiers"]:
            self.assertEqual(Path(f).resolve().parent, self.sorties.resolve())

    def test_outil_sans_reseau_ni_ecriture_de_donnees(self) -> None:
        source = OUTIL.read_text(encoding="utf-8")
        for module in ("socket", "urllib", "http.client", "requests", "subprocess"):
            self.assertNotIn(f"import {module}", source)
        avant = {f.name: f.stat().st_mtime_ns for f in self.donnees.iterdir()}
        self.ok("situation")
        self.assertEqual(avant, {f.name: f.stat().st_mtime_ns for f in self.donnees.iterdir()})


class Integrite(unittest.TestCase):
    """Runs without an export: the identifier of a stored result must match its content."""

    @classmethod
    def setUpClass(cls) -> None:
        import importlib.util
        spec = importlib.util.spec_from_file_location("ituri_outil", OUTIL)
        cls.m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.m)

    def test_resultat_intact_accepte(self) -> None:
        charge = {"outil": "serie", "filtres": {"maladie": "IRA"}, "lignes": [{"semaine": 40, "cas": 12}]}
        self.m.verifier_integrite(self.m.identifiant_de(charge), charge)

    def test_resultat_modifie_refuse(self) -> None:
        charge = {"outil": "serie", "filtres": {"maladie": "IRA"}, "lignes": [{"semaine": 40, "cas": 12}]}
        identifiant = self.m.identifiant_de(charge)
        charge["lignes"][0]["cas"] = 13
        with self.assertRaises(self.m.Erreur):
            self.m.verifier_integrite(identifiant, charge)


class Accord(unittest.TestCase):
    """Runs without an export: the agreement record and the purge of real data."""

    @classmethod
    def setUpClass(cls) -> None:
        import importlib.util
        spec = importlib.util.spec_from_file_location("ituri_outil_accord", OUTIL)
        cls.m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.m)
        spec = importlib.util.spec_from_file_location("ituri_purger", RACINE / "export" / "purger.py")
        cls.p = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.p)

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.t = Path(self.temp.name)
        self.copie = self.t / "accord_signe.pdf"
        self.copie.write_bytes(b"accord signe")
        import hashlib
        auj = dt.date.today()
        self.valide = {
            "accorde_par": "Direction provinciale de la santé", "reference": "Accord 2027-01",
            "empreinte_document_signe": hashlib.sha256(b"accord signe").hexdigest(), "chemin_document_signe": str(self.copie),
            "date_accord": (auj - dt.timedelta(days=1)).isoformat(), "echeance": (auj + dt.timedelta(days=30)).isoformat(),
            "personnes_autorisees": ["analyste"], "couvre_envoi_a_anthropic_avec_abonnement": True,
            "reglage_entrainement_desactive": True, "exclusions": "",
        }
        self.ancien = os.environ.get("ITURI_ACCORD")
        os.environ["ITURI_ACCORD"] = str(self.t / "accord.json")

    def tearDown(self) -> None:
        if self.ancien is None:
            os.environ.pop("ITURI_ACCORD", None)
        else:
            os.environ["ITURI_ACCORD"] = self.ancien
        self.temp.cleanup()

    def verifier(self, **changement) -> None:
        (self.t / "accord.json").write_text(json.dumps({**self.valide, **changement}), encoding="utf-8")
        self.m.verifier_accord()

    def test_accord_complet_accepte(self) -> None:
        self.verifier()

    def test_reference_et_document_signe_exiges(self) -> None:
        for changement in ({"reference": " "}, {"empreinte_document_signe": ""}, {"empreinte_document_signe": "0" * 64},
                           {"chemin_document_signe": str(self.t / "absent.pdf")}):
            with self.assertRaises(self.m.Erreur, msg=changement):
                self.verifier(**changement)

    def test_accord_expire_renvoie_a_la_purge(self) -> None:
        with self.assertRaisesRegex(self.m.Erreur, "purger"):
            self.verifier(echeance=(dt.date.today() - dt.timedelta(days=1)).isoformat())

    def test_purge_supprime_les_donnees_reelles_et_les_resultats(self) -> None:
        reelles, resultats = self.t / "data" / "reelles", self.t / "data" / "resultats"
        reelles.mkdir(parents=True)
        resultats.mkdir()
        (reelles / "catalogue.json").write_text(json.dumps({"synthetique": False}), encoding="utf-8")
        (resultats / "r-000000000000.json").write_text("{}", encoding="utf-8")
        self.assertEqual(len(self.p.purger(reelles, resultats)), 2)
        self.assertFalse(reelles.exists() or resultats.exists())

    def test_purge_refuse_un_export_synthetique(self) -> None:
        synth = self.t / "data" / "synthetic"
        synth.mkdir(parents=True)
        (synth / "catalogue.json").write_text(json.dumps({"synthetique": True}), encoding="utf-8")
        with self.assertRaises(SystemExit):
            self.p.purger(synth, self.t / "data" / "resultats")
        self.assertTrue(synth.exists())


if __name__ == "__main__":
    unittest.main()
