"""An invented export, to run the web app and its tests without R and without the surveillance pipeline.

    python demo/creer_demo.py              writes data/demo/ (Git ignores data/)
    python demo/creer_demo.py <dossier>    writes another folder

Every zone, value and name is invented (zones Alpha to Hotel), with the tables and columns the R export writes, marked
as synthetic in catalogue.json. Some zone-weeks have 1 to 4 deaths, so the masking and the death ranges show; one zone
has a malaria confirmation break, one a missing week. Use it with ITURI_DONNEES=data/demo. It says nothing about the
real province: for answers that resemble it, use the synthetic export of the pipeline (export/exporter.R).
"""
from __future__ import annotations

import csv
import datetime as dt
import json
import random
import shutil
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
ORIGINE = dt.date(2026, 1, 5)
SEMAINES = 20
ZONES = [("ALPHA", "Alpha", 182000), ("BRAVO", "Bravo", 241000), ("CHARLIE", "Charlie", 97000), ("DELTA", "Delta", 158000),
         ("ECHO", "Echo", 305000), ("FOXTROT", "Foxtrot", 121000), ("GOLF", "Golf", 76000), ("HOTEL", "Hotel", 133000)]
# (code, name, weekly cases per 100 000 inhabitants, deaths per 1 000 cases). CHOLERA is monitored with no line.
MALADIES = [("IRA", "Infections respiratoires aiguës", 60, 2), ("PALUDISME SUSP", "Paludisme suspect", 220, 1),
            ("PALUDISME CONF", "Paludisme confirmé", 130, 1), ("ROUGEOLE", "Rougeole", 6, 12),
            ("FHA", "Fièvres hémorragiques aiguës", 1.5, 120), ("CHOLERA", "Choléra", 0, 0)]
# A zone that stops sending confirmed malaria from this week, and a zone-week that did not report.
RUPTURE = ("GOLF", 15)
ABSENTE = ("CHARLIE", 19)


def ecrire(dossier: Path, nom: str, colonnes: list[str], lignes: list[list]) -> None:
    with (dossier / f"{nom}.csv").open("w", encoding="utf-8", newline="") as flux:
        ecrivain = csv.writer(flux)
        ecrivain.writerow(colonnes)
        ecrivain.writerows(lignes)


def observations(alea: random.Random) -> list[tuple[str, int, str, int, int]]:
    """(zone, week, disease, cases, deaths), one line per zone, week and disease with cases."""
    lignes = []
    for zs, _, pop in ZONES:
        for s in range(1, SEMAINES + 1):
            if (zs, s) == ABSENTE:
                continue
            for code, _, taux, letalite in MALADIES:
                if not taux:
                    continue
                vague = 1 + 0.6 * (code == "ROUGEOLE") * max(0, 6 - abs(s - 12)) / 6
                cas = int(alea.gauss(taux * pop / 1e5 * vague, taux * pop / 1e5 * 0.18))
                if code == "PALUDISME CONF" and zs == RUPTURE[0] and s >= RUPTURE[1]:
                    continue
                if cas <= 0:
                    continue
                deces = sum(alea.random() < letalite / 1000 for _ in range(cas))
                lignes.append((zs, s, code, cas, deces))
    return lignes


def creer(dossier: Path, graine: int = 7) -> Path:
    """Write the invented export to dossier (replaced if it holds an earlier demo) and return it."""
    if (dossier / "catalogue.json").is_file():
        ancien = json.loads((dossier / "catalogue.json").read_text(encoding="utf-8"))
        if ancien.get("source", {}).get("fichier") != "demo-inventee":
            raise SystemExit(f"{dossier} holds another export: choose an empty folder.")
        shutil.rmtree(dossier)
    dossier.mkdir(parents=True)
    alea = random.Random(graine)
    obs = observations(alea)
    nom = {z: n for z, n, _ in ZONES}
    pop = {z: p for z, _, p in ZONES}
    date = {s: (ORIGINE + dt.timedelta(days=7 * (s - 1))).isoformat() for s in range(1, SEMAINES + 1)}
    libelle = {c: n for c, n, _, _ in MALADIES}

    catalogue = {
        "synthetique": True,
        "source": {"fichier": "demo-inventee", "sha256": "de" * 32},
        "semaine_max": SEMAINES, "semaine_declaration": 12, "origine_semaine1": ORIGINE.isoformat(),
        "zones": [{"code": z, "nom": n, "population": p} for z, n, p in ZONES],
        "maladies": [{"code": c, "nom": n, "lignes_dans_la_base": bool(t)} for c, n, t, _ in MALADIES],
        "seuils_alerte": {"rougeole": "Seuil inventé pour la démonstration : 5 cas dans une zone en une semaine",
                          "meningite": "Seuil inventé pour la démonstration"},
        "tables": ["observations", "rapportage", "ruptures", "positivite", "evolutions", "alertes", "journal", "conflits"],
        "export": {"date": "2026-05-25T08:00:00Z", "commit_pipeline": "demo", "revision": 1},
    }
    (dossier / "catalogue.json").write_text(json.dumps(catalogue, ensure_ascii=False, indent=1), encoding="utf-8")
    ecrire(dossier, "observations", ["zs", "zone", "semaine", "date", "maladie", "libelle", "cas", "deces", "pop"],
           [[z, nom[z], s, date[s], m, libelle[m], c, d, pop[z]] for z, s, m, c, d in obs])

    rapporte = {(z, s) for z, s, *_ in obs}
    lignes_rapportage = []
    for s in range(1, SEMAINES + 1):
        for z in pop:
            faites = [x for x in range(1, s + 1) if (z, x) in rapporte]
            fenetre = range(max(1, s - 3), s + 1)
            manquantes = [f"S{x}" for x in fenetre if (z, x) not in rapporte]
            lignes_rapportage.append([s, z, nom[z], "TRUE" if (z, s) in rapporte else "FALSE", len(faites), round(len(faites) / s, 4),
                                      round((len(fenetre) - len(manquantes)) / len(fenetre), 4), ", ".join(manquantes)])
    ecrire(dossier, "rapportage", ["semaine_ref", "zs", "zone", "a_rapporte", "sem_rapportees", "couverture", "couverture_4s", "manquantes_4s"],
           lignes_rapportage)
    ecrire(dossier, "ruptures", ["semaine_ref", "zs", "zone", "positivite_base", "conf_egal_susp", "debut_rupture"],
           [[s, z, nom[z], 0.59, "FALSE", RUPTURE[1] if z == RUPTURE[0] and s >= RUPTURE[1] else ""]
            for s in range(1, SEMAINES + 1) for z in pop])

    cas = {(z, s, m): c for z, s, m, c, _ in obs}

    def somme(m: str, s: int, zones) -> int:
        return sum(cas.get((z, s, m), 0) for z in zones)

    positivite = []
    for s in range(1, SEMAINES + 1):
        susp, conf = somme("PALUDISME SUSP", s, pop), somme("PALUDISME CONF", s, pop)
        hors = [z for z in pop if not (z == RUPTURE[0] and s >= RUPTURE[1])]
        positivite.append([s, s, round(conf / susp, 4), round(somme("PALUDISME CONF", s, hors) / somme("PALUDISME SUSP", s, hors), 4), len(hors)])
    ecrire(dossier, "positivite", ["semaine_ref", "semaine", "brute", "corrigee", "zones_valides"], positivite)

    evolutions = []
    for s in range(1, SEMAINES + 1):
        communes = [z for z in pop if (z, s) in rapporte and (z, s - 1) in rapporte]
        for code, _, taux, _ in MALADIES:
            if not taux:
                continue
            avec_ligne = [z for z in communes if (z, s, code) in cas and (z, s - 1, code) in cas]
            base = somme(code, s - 1, avec_ligne)
            variation = round(somme(code, s, avec_ligne) / base - 1, 4) if base else ""
            evolutions.append([s, code, somme(code, s, pop), variation, base, len(communes), len(avec_ligne)])
    ecrire(dossier, "evolutions", ["semaine_ref", "maladie", "cas_province", "variation", "cas_base_comparable", "zones_comparables",
                                   "zones_comparables_avec_ligne"], evolutions)
    ecrire(dossier, "alertes", ["semaine_ref", "zs", "zone", "maladie", "statut", "cas", "taux_100k"],
           [[s, z, nom[z], "ROUGEOLE", "alerte", c, ""] for (z, s, m), c in sorted(cas.items()) if m == "ROUGEOLE" and c >= 5])
    ecrire(dossier, "journal", ["regle", "occurrences", "action"],
           [["Lignes strictement dupliquées", 3, "Supprimées"], ["Décès supérieurs aux cas", 1, "Ramenés au nombre de cas"]])
    ecrire(dossier, "conflits", ["zs", "zone", "semaine", "maladie", "valeurs"], [["ECHO", "Echo", 9, "IRA", "182 / 191"]])
    return dossier


if __name__ == "__main__":
    cible = Path(sys.argv[1]) if len(sys.argv) > 1 else RACINE / "data" / "demo"
    print(f"Invented export written to {creer(cible)}. Run the web app on it with ITURI_DONNEES={cible}.")
