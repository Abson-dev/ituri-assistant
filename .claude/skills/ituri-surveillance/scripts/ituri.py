#!/usr/bin/env python3
"""Read-only tools over the Ituri surveillance tables exported from the R pipeline.

Standard library only, no network access. Every command prints one JSON object. Rule-based
indicators are read from the export, never recomputed here; this file only filters and sums.
"""

from __future__ import annotations

import argparse
import bisect
import csv
import datetime as dt
import difflib
import hashlib
import json
import os
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any

RACINE = Path(__file__).resolve().parents[4]
CHEMIN_LIMITES = Path(__file__).resolve().with_name("limites.json")
CHEMIN_COLONNES = Path(__file__).resolve().with_name("colonnes_autorisees.json")
MAX_LIGNES = 500
BASE_MIN_VARIATION = 10  # Same threshold as the dashboard's change column.
MALADIES_PALU_CONF = {"PALUDISME CONF"}


class Erreur(Exception):
    """A request the agent can correct: returned as JSON with exit code 2."""


def chemin_accord() -> Path:
    return Path(os.environ.get("ITURI_ACCORD", RACINE / "accord.local.json"))


def verifier_accord() -> None:
    """Real data needs the agreement recorded by the user on this computer, still in force."""
    chemin = chemin_accord()
    refus = "Refus : données réelles sans accord valide"
    if not chemin.is_file():
        raise Erreur(f"{refus} (aucun fichier d'accord sur ce poste).")
    try:
        a = json.loads(chemin.read_text(encoding="utf-8"))
        debut = dt.date.fromisoformat(a["date_accord"])
        fin = dt.date.fromisoformat(a["echeance"])
    except (ValueError, KeyError, TypeError) as exc:
        raise Erreur(f"{refus} (fichier d'accord illisible).") from exc
    aujourd_hui = dt.date.today()
    if not str(a.get("accorde_par", "")).strip():
        raise Erreur(f"{refus} (accorde_par vide).")
    if not str(a.get("reference", "")).strip():
        raise Erreur(f"{refus} (reference vide : numéro ou titre de l'accord signé).")
    empreinte = str(a.get("empreinte_document_signe", "")).strip().lower()
    if not re.fullmatch(r"[0-9a-f]{64}", empreinte):
        raise Erreur(f"{refus} (empreinte_document_signe doit être le SHA-256 du document signé).")
    copie = str(a.get("chemin_document_signe", "")).strip()
    if copie:
        if not Path(copie).is_file():
            raise Erreur(f"{refus} (document signé introuvable : {copie}).")
        if hashlib.sha256(Path(copie).read_bytes()).hexdigest() != empreinte:
            raise Erreur(f"{refus} (le document signé ne correspond pas à empreinte_document_signe).")
    if debut > aujourd_hui:
        raise Erreur(f"{refus} (date d'accord dans le futur).")
    if fin < aujourd_hui:
        raise Erreur(f"{refus} (accord expiré le {fin} : supprimer les données réelles avec python export/purger.py).")
    if a.get("couvre_envoi_a_anthropic_avec_abonnement") is not True:
        raise Erreur(f"{refus} (envoi à Anthropic avec abonnement non couvert).")
    if a.get("reglage_entrainement_desactive") is not True:
        raise Erreur(f"{refus} (réglage d'entraînement non confirmé comme désactivé).")
    if not a.get("personnes_autorisees"):
        raise Erreur(f"{refus} (personnes_autorisees vide).")
    if str(a.get("exclusions", "")).strip():
        raise Erreur(f"{refus} (exclusions pas encore prises en charge).")


def lire_limites(chemin: Path = CHEMIN_LIMITES) -> dict[str, int]:
    """The small-count rule (provisional, see limites.json). A missing or invalid file stops the tool: never unmasked."""
    try:
        seuil = json.loads(chemin.read_text(encoding="utf-8"))["masquer_deces_sous"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise Erreur(f"Configuration {chemin.name} illisible : masquer_deces_sous attendu.") from exc
    if type(seuil) is not int or seuil < 1:
        raise Erreur(f"Configuration {chemin.name} : masquer_deces_sous doit être un entier d'au moins 1.")
    return {"seuil_deces": seuil}


def masquer_deces(deces: float | None, seuil: int) -> tuple[float | None, bool]:
    """Deaths from 1 to seuil - 1 in a zone become None, flagged as masked. Zero and missing stay as they are."""
    if deces is not None and 0 < deces < seuil:
        return None, True
    return deces, False


def repere_masquage(seuil: int, lignes: list[dict[str, Any]]) -> list[str]:
    if not any(ligne.get("deces_masque") for ligne in lignes):
        return []
    return [
        f"Décès masqués (deces : null, deces_masque : true) : entre 1 et {seuil - 1} décès dans une zone de santé, "
        f"valeur retirée (moins de {seuil}) pour protéger les personnes. Règle provisoire, à valider avec les "
        "propriétaires des données. Les cas et les totaux provinciaux ne sont pas masqués. "
        "Ne cherche pas à retrouver une valeur masquée par différence."
    ]


def colonnes_autorisees(chemin: Path = CHEMIN_COLONNES) -> dict[str, list[str]]:
    try:
        brut = json.loads(chemin.read_text(encoding="utf-8"))
        return {nom: list(colonnes) for nom, colonnes in brut.items() if not nom.startswith("_")}
    except (OSError, ValueError, AttributeError, TypeError) as exc:
        raise Erreur(f"Configuration {chemin.name} illisible : refus de lire les tables.") from exc


def verifier_colonnes(nom: str, colonnes: list[str], autorisees: dict[str, list[str]]) -> None:
    """A table is read only if its columns are exactly those listed for it."""
    if nom not in autorisees:
        raise Erreur(f"Refus : la table {nom!r} n'est pas dans la liste des colonnes autorisées.")
    hors = [c for c in colonnes if c not in autorisees[nom]]
    if hors:
        raise Erreur(f"Refus : la table {nom} a des colonnes hors de la liste autorisée ({', '.join(hors)}). "
                     "Vérifier l'export avant de l'utiliser.")
    manquantes = [c for c in autorisees[nom] if c not in colonnes]
    if manquantes:
        raise Erreur(f"Refus : la table {nom} n'a pas les colonnes attendues ({', '.join(manquantes)}). "
                     "Relancer export/exporter.R.")


VALEUR_CONFLIT = re.compile(r"-?\d+(?:\.\d+)?|NA")


def lire_valeurs_conflit(texte: str) -> list[float | None] | None:
    """The conflicting case totals, as numbers. Anything else in this free-text field is never passed on: None."""
    morceaux = [m.strip() for m in texte.split("/")]
    if not all(VALEUR_CONFLIT.fullmatch(m) for m in morceaux):
        return None
    return [None if m == "NA" else float(m) for m in morceaux]


def normaliser(texte: str) -> str:
    sans_accent = unicodedata.normalize("NFKD", texte)
    sans_accent = "".join(c for c in sans_accent if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", sans_accent).strip().casefold()


def nombre(valeur: str) -> float | None:
    return None if valeur == "" else float(valeur)


def entier(valeur: str) -> int | None:
    return None if valeur == "" else int(float(valeur))


class Donnees:
    def __init__(self, dossier: Path) -> None:
        self.dossier = dossier
        chemin = dossier / "catalogue.json"
        if not chemin.is_file():
            raise Erreur(f"Export introuvable dans {dossier}. Lancer export/exporter.R.")
        self.catalogue = json.loads(chemin.read_text(encoding="utf-8"))
        # Anything not explicitly marked is refused, and real data must pass the agreement check.
        marque = self.catalogue.get("synthetique")
        if marque is False:
            verifier_accord()
        elif marque is not True:
            raise Erreur("Refus : export sans indication synthétique ou réelle.")
        self.semaine_max = int(self.catalogue["semaine_max"])
        self.origine = dt.date.fromisoformat(self.catalogue["origine_semaine1"])
        self.zones = {z["code"]: z for z in self.catalogue["zones"]}
        self.maladies = {m["code"]: m for m in self.catalogue["maladies"]}
        self.pop_totale = sum(z["population"] for z in self.zones.values())
        self.seuil_deces = lire_limites()["seuil_deces"]
        self.colonnes = colonnes_autorisees()
        self._tables: dict[str, list[dict[str, str]]] = {}

    def table(self, nom: str) -> list[dict[str, str]]:
        if nom not in self._tables:
            with (self.dossier / f"{nom}.csv").open(encoding="utf-8", newline="") as flux:
                lecteur = csv.DictReader(flux)
                verifier_colonnes(nom, list(lecteur.fieldnames or []), self.colonnes)
                self._tables[nom] = list(lecteur)
        return self._tables[nom]

    @property
    def source(self) -> dict[str, Any]:
        s = self.catalogue["source"]
        return {"fichier": s["fichier"], "sha256": s["sha256"], "synthetique": self.catalogue["synthetique"]}

    def date(self, semaine: int) -> str:
        return (self.origine + dt.timedelta(days=7 * (semaine - 1))).isoformat()

    def trouver(self, valeur: str, table: dict[str, dict[str, Any]], genre: str) -> str:
        cible = normaliser(valeur)
        noms = {normaliser(code): code for code in table}
        noms.update({normaliser(item["nom"]): code for code, item in table.items()})
        if cible in noms:
            return noms[cible]
        proches = [noms[c] for c in noms if cible and cible in c]
        proches += [noms[c] for c in difflib.get_close_matches(cible, list(noms), n=3, cutoff=0.6)]
        uniques = list(dict.fromkeys(proches))[:6]
        aide = f" Codes proches : {', '.join(uniques)}." if uniques else " Voir la commande catalogue."
        raise Erreur(f"{genre} inconnue : {valeur!r}.{aide}")

    def maladie(self, valeur: str) -> str:
        return self.trouver(valeur, self.maladies, "Maladie")

    def zone(self, valeur: str) -> str:
        return self.trouver(valeur, self.zones, "Zone")

    def semaine(self, valeur: int | None, nom: str = "semaine") -> int:
        if valeur is None:
            return self.semaine_max
        if not 1 <= valeur <= self.semaine_max:
            raise Erreur(f"{nom} {valeur} hors limites : les données couvrent S1 à S{self.semaine_max}.")
        return valeur

    def periode(self, de: int | None, a: int | None) -> tuple[int, int]:
        debut, fin = self.semaine(de if de is not None else 1, "de"), self.semaine(a, "a")
        if debut > fin:
            raise Erreur(f"Période invalide : S{debut} est après S{fin}.")
        return debut, fin

    def zones_ayant_rapporte(self, semaine: int) -> set[str]:
        return {
            l["zs"]
            for l in self.table("rapportage")
            if int(l["semaine_ref"]) == semaine and l["a_rapporte"] == "TRUE"
        }

    def ruptures(self, semaine: int) -> dict[str, int]:
        """Zones with a malaria confirmation break, as known at this week (dashboard rule)."""
        return {
            l["zs"]: int(float(l["debut_rupture"]))
            for l in self.table("ruptures")
            if int(l["semaine_ref"]) == semaine and l["debut_rupture"] != ""
        }


def repere_rupture(d: Donnees, maladie: str, semaine: int, zones: list[str] | None) -> list[str]:
    if maladie not in MALADIES_PALU_CONF:
        return []
    ruptures = d.ruptures(semaine)
    if zones is not None:
        ruptures = {z: s for z, s in ruptures.items() if z in zones}
    if not ruptures:
        return []
    detail = ", ".join(f"{d.zones[z]['nom']} (S{s})" for z, s in sorted(ruptures.items(), key=lambda x: x[1]))
    return [
        "Confirmation du paludisme interrompue, début entre parenthèses : "
        f"{detail}. Les cas confirmés y mesurent le dépistage ou la déclaration, pas la maladie."
    ]


def repere_semaine_partielle(d: Donnees, a_rapporte: dict[int, int]) -> list[str]:
    total = len(d.zones)
    partielles = [f"S{s} ({n}/{total})" for s, n in sorted(a_rapporte.items()) if n < total]
    if not partielles:
        return []
    return [
        "Totaux provinciaux partiels, zones ayant rapporté entre parenthèses : "
        f"{', '.join(partielles)}. Ne pas comparer ces totaux bruts entre semaines."
    ]


def serie(d: Donnees, a: argparse.Namespace) -> dict[str, Any]:
    maladie = d.maladie(a.maladie)
    debut, fin = d.periode(a.de, a.a)
    zones = [d.zone(z) for z in a.zone] if a.zone else None
    obs = [l for l in d.table("observations") if l["maladie"] == maladie and debut <= int(l["semaine"]) <= fin]
    lignes: list[dict[str, Any]] = []
    avertissements: list[str] = []

    if zones is None:
        rapporte = {s: len(d.zones_ayant_rapporte(s)) for s in range(debut, fin + 1)}
        for s in range(debut, fin + 1):
            ici = [l for l in obs if int(l["semaine"]) == s]
            # No line in any zone is not a confirmed zero. The dashboard draws these weeks as 0.
            cas = sum(float(l["cas"]) for l in ici) if ici else None
            lignes.append({
                "territoire": "Province", "semaine": s, "date": d.date(s), "cas": cas,
                "deces": sum(float(l["deces"]) for l in ici) if ici else None,
                "taux_100k": cas / d.pop_totale * 1e5 if ici else None,
                "zones_rapportees": rapporte[s], "zones_avec_ligne": len(ici),
                "statut": "ligne_presente" if ici else "aucune_ligne_dans_la_base",
            })
        avertissements += repere_semaine_partielle(d, rapporte)
        if any(l["cas"] is None for l in lignes):
            avertissements.append("Valeur nulle = aucune ligne dans la base, ce qui n'est pas un zéro confirmé.")
    else:
        index = {(l["zs"], int(l["semaine"])): l for l in obs}
        for z in zones:
            for s in range(debut, fin + 1):
                ligne = index.get((z, s))
                base = {"territoire": d.zones[z]["nom"], "code_zone": z, "semaine": s, "date": d.date(s)}
                if ligne:
                    cas = float(ligne["cas"])
                    deces, masque = masquer_deces(float(ligne["deces"]), d.seuil_deces)
                    lignes.append({**base, "cas": cas, "deces": deces, "deces_masque": masque,
                                   "taux_100k": cas / d.zones[z]["population"] * 1e5, "statut": "ligne_presente"})
                else:
                    statut = "zone_a_rapporte_sans_cette_maladie" if z in d.zones_ayant_rapporte(s) else "zone_n_a_pas_rapporte"
                    lignes.append({**base, "cas": None, "deces": None, "deces_masque": False, "taux_100k": None,
                                   "statut": statut})
        if any(l["cas"] is None for l in lignes):
            avertissements.append("Valeur nulle = aucune ligne dans la base, ce qui n'est pas un zéro confirmé.")
        avertissements += repere_masquage(d.seuil_deces, lignes)
    avertissements += repere_rupture(d, maladie, fin, zones)
    return reponse(d, "serie", {"maladie": maladie, "zones": zones or "province", "de": debut, "a": fin}, lignes, avertissements)


def classement(d: Donnees, a: argparse.Namespace) -> dict[str, Any]:
    maladie = d.maladie(a.maladie)
    debut, fin = d.periode(a.de, a.a)
    if not 1 <= a.top <= len(d.zones):
        raise Erreur(f"top doit être entre 1 et {len(d.zones)}.")
    cumul: dict[str, dict[str, float]] = {}
    for l in d.table("observations"):
        if l["maladie"] == maladie and debut <= int(l["semaine"]) <= fin:
            c = cumul.setdefault(l["zs"], {"cas": 0.0, "deces": 0.0})
            c["cas"] += float(l["cas"])
            c["deces"] += float(l["deces"])
    n_semaines = fin - debut + 1
    presence = {z: 0 for z in d.zones}
    for s in range(debut, fin + 1):
        for z in d.zones_ayant_rapporte(s):
            presence[z] += 1
    lignes = [
        {"zone": d.zones[z]["nom"], "code_zone": z, "cas": v["cas"],
         **dict(zip(("deces", "deces_masque"), masquer_deces(v["deces"], d.seuil_deces))),
         "taux_100k": v["cas"] / d.zones[z]["population"] * 1e5,
         "semaines_rapportees": presence[z], "semaines_periode": n_semaines}
        for z, v in cumul.items() if v["cas"] > 0
    ]
    cle = "taux_100k" if a.mesure == "taux" else "cas"
    lignes.sort(key=lambda l: (-l[cle], l["code_zone"]))
    for rang, ligne in enumerate(lignes, start=1):
        ligne["rang"] = rang
    retenues = lignes[: a.top]
    avertissements = []
    incompletes = [l["zone"] for l in retenues if l["semaines_rapportees"] < n_semaines]
    if incompletes:
        avertissements.append(
            f"Rang à lire avec prudence, semaines manquantes dans : {', '.join(incompletes)}."
        )
    avertissements += repere_masquage(d.seuil_deces, retenues)
    avertissements += repere_rupture(d, maladie, fin, None)
    return reponse(d, "classement", {"maladie": maladie, "de": debut, "a": fin, "mesure": a.mesure, "top": a.top}, retenues, avertissements)


def situation(d: Donnees, a: argparse.Namespace) -> dict[str, Any]:
    s = d.semaine(a.semaine)
    evo = {l["maladie"]: l for l in d.table("evolutions") if int(l["semaine_ref"]) == s}
    totaux: dict[str, dict[str, float]] = {}
    for l in d.table("observations"):
        if int(l["semaine"]) <= s:
            t = totaux.setdefault(l["maladie"], {"cumul": 0.0, "cumul_deces": 0.0, "deces": 0.0, "lignes": 0})
            t["cumul"] += float(l["cas"])
            t["cumul_deces"] += float(l["deces"])
            if int(l["semaine"]) == s:
                t["deces"] += float(l["deces"])
                t["lignes"] += 1
    lignes = []
    for code, m in d.maladies.items():
        e, t = evo.get(code), totaux.get(code)
        if not e or not t or t["cumul"] == 0:
            continue
        base = float(e["cas_base_comparable"])
        variation = nombre(e["variation"]) if base >= BASE_MIN_VARIATION else None
        lignes.append({
            "maladie": m["nom"], "code": code,
            "cas_semaine": float(e["cas_province"]) if t["lignes"] else None,
            "deces_semaine": t["deces"] if t["lignes"] else None,
            "zones_avec_ligne": t["lignes"],
            "variation_zones_comparables": variation, "zones_comparables": int(e["zones_comparables"]),
            "zones_comparables_avec_ligne": int(e["zones_comparables_avec_ligne"]),
            "cumul_cas": t["cumul"], "cumul_deces": t["cumul_deces"],
        })
    presentes = d.zones_ayant_rapporte(s)
    absentes = [d.zones[z]["nom"] for z in sorted(set(d.zones) - presentes)]
    pos = next((l for l in d.table("positivite") if int(l["semaine_ref"]) == s and int(l["semaine"]) == s), None)
    ruptures = d.ruptures(s)
    alertes = [
        {"zone": l["zone"], "maladie": d.maladies[l["maladie"]]["nom"], "statut": l["statut"], "cas": float(l["cas"]), "taux_100k": nombre(l["taux_100k"])}
        for l in d.table("alertes") if int(l["semaine_ref"]) == s
    ]
    resume = {
        "semaine": s, "date_debut": d.date(s),
        "zones_rapportees": len(presentes), "zones_total": len(d.zones), "zones_absentes": absentes,
        "confirmes_sur_suspects_toutes_zones": nombre(pos["brute"]) if pos else None,
        "confirmes_sur_suspects_hors_ruptures": nombre(pos["corrigee"]) if pos else None,
        "zones_en_rupture": [{"zone": d.zones[z]["nom"], "depuis": x} for z, x in sorted(ruptures.items(), key=lambda v: v[1])],
        "alertes": alertes,
        "seuils_alerte": d.catalogue["seuils_alerte"],
        "maladies_suivies_sans_aucune_ligne": [m["nom"] for m in d.maladies.values() if not m["lignes_dans_la_base"]],
    }
    avertissements = [
        "La variation porte sur les zones ayant rapporté les deux semaines, à partir de 10 cas ; sinon elle est nulle.",
        "Le rapport confirmés / suspects n'est qu'un indicateur approché : le nombre de patients testés n'est pas dans la base.",
    ]
    if any(l["cas_semaine"] is None for l in lignes):
        avertissements.append("Valeur nulle = aucune ligne dans la base cette semaine, ce qui n'est pas un zéro confirmé.")
    return reponse(d, "situation", {"semaine": s}, lignes, avertissements, resume)


def qualite(d: Donnees, a: argparse.Namespace) -> dict[str, Any]:
    s = d.semaine(a.semaine)
    zone = d.zone(a.zone) if a.zone else None
    lignes = [
        {"zone": l["zone"], "code_zone": l["zs"], "a_rapporte_cette_semaine": l["a_rapporte"] == "TRUE",
         "semaines_rapportees": int(l["sem_rapportees"]), "semaines_attendues": s,
         "couverture": float(l["couverture"]), "couverture_4_semaines": float(l["couverture_4s"]),
         "semaines_manquantes_sur_4": l["manquantes_4s"]}
        for l in d.table("rapportage")
        if int(l["semaine_ref"]) == s and (zone is None or l["zs"] == zone)
    ]
    lignes.sort(key=lambda l: (l["couverture_4_semaines"], l["couverture"], l["code_zone"]))
    ruptures = d.ruptures(s)
    # The free-text field valeurs is passed on only as numbers: any other text could carry details on a person.
    conflits = [
        {"zone": l["zone"], "semaine": int(l["semaine"]), "maladie": d.maladies.get(l["maladie"], {}).get("nom", l["maladie"]),
         "cas_en_conflit": lire_valeurs_conflit(l["valeurs"])}
        for l in d.table("conflits") if zone is None or l["zs"] == zone
    ]
    avertissements = ["Une zone-semaine compte comme rapportée si la zone a soumis au moins une ligne."]
    if any(c["cas_en_conflit"] is None for c in conflits):
        avertissements.append("Conflit avec des valeurs non numériques (cas_en_conflit : null) : texte retiré, "
                              "à consulter avec la DPS hors de cet outil.")
    resume = {
        "zones_en_rupture": [{"zone": d.zones[z]["nom"], "depuis": x} for z, x in sorted(ruptures.items(), key=lambda v: v[1]) if zone is None or z == zone],
        "conflits_a_arbitrer_avec_la_dps": conflits,
        "journal_base_entiere": [{"regle": l["regle"], "occurrences": int(l["occurrences"]), "action": l["action"]} for l in d.table("journal")],
    }
    return reponse(d, "qualite", {"semaine": s, "zone": zone or "toutes"}, lignes, avertissements, resume)


def catalogue(d: Donnees, a: argparse.Namespace) -> dict[str, Any]:
    zones = [{"code": z["code"], "nom": z["nom"], "population": z["population"]} for z in d.catalogue["zones"]]
    maladies = list(d.catalogue["maladies"])
    if a.chercher:
        cible = normaliser(a.chercher)
        zones = [z for z in zones if cible in normaliser(z["nom"])]
        maladies = [m for m in maladies if cible in normaliser(m["nom"]) or cible in normaliser(m["code"])]
    return {
        "ok": True, "outil": "catalogue", "source": d.source,
        "semaines": {"de": 1, "a": d.semaine_max},
        "semaine_declaration_ebola": d.catalogue["semaine_declaration"],
        "seuils_alerte": d.catalogue["seuils_alerte"],
        "zones": zones, "maladies": maladies,
    }


def reponse(d: Donnees, outil: str, filtres: dict[str, Any], lignes: list[dict[str, Any]],
            avertissements: list[str], resume: dict[str, Any] | None = None) -> dict[str, Any]:
    if len(lignes) > MAX_LIGNES:
        raise Erreur(f"Résultat trop large ({len(lignes)} lignes, limite {MAX_LIGNES}) : réduire la période ou le nombre de zones.")
    charge = {"outil": outil, "filtres": filtres, "source": d.source, "avertissements": avertissements, "resume": resume, "lignes": lignes}
    # Same request on the same base gives the same identifier.
    identifiant = identifiant_de(charge)
    dossier = dossier_resultats(d)
    dossier.mkdir(parents=True, exist_ok=True)
    (dossier / f"{identifiant}.json").write_text(json.dumps(charge, ensure_ascii=False), encoding="utf-8")
    sortie = {"ok": True, "resultat_id": identifiant, **charge}
    return {k: v for k, v in sortie.items() if v is not None}


def identifiant_de(charge: dict[str, Any]) -> str:
    """The identifier of a result is the start of the SHA-256 of its content."""
    empreinte = hashlib.sha256(json.dumps(charge, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
    return f"r-{empreinte[:12]}"


def verifier_integrite(identifiant: str, charge: dict[str, Any]) -> None:
    """Refuses a stored result whose content no longer matches its identifier (edited after the tool wrote it)."""
    if identifiant_de(charge) != identifiant:
        raise Erreur(f"Résultat {identifiant} modifié après sa production : relancer l'outil qui l'a produit.")


def dossier_resultats(d: Donnees) -> Path:
    return d.dossier.parent / "resultats"


def charger_resultats(d: Donnees, ids: list[str]) -> list[tuple[str, dict[str, Any]]]:
    """Stored results, refused if unknown, edited after the tool wrote them, or produced on another base."""
    resultats = []
    for identifiant in ids:
        if not re.fullmatch(r"r-[0-9a-f]{12}", identifiant):
            raise Erreur(f"Identifiant invalide : {identifiant!r}.")
        chemin = dossier_resultats(d) / f"{identifiant}.json"
        if not chemin.is_file():
            raise Erreur(f"Résultat inconnu : {identifiant}. Relancer l'outil qui l'a produit.")
        charge = json.loads(chemin.read_text(encoding="utf-8"))
        verifier_integrite(identifiant, charge)
        resultats.append((identifiant, charge))
    for _, r in resultats:
        if r["source"]["sha256"] != d.source["sha256"]:
            raise Erreur("Résultat produit sur une autre base : relancer l'outil.")
    return resultats


def publier(d: Donnees, a: argparse.Namespace) -> dict[str, Any]:
    """Writes files only from stored results, so a published table cannot hold invented values."""
    sortie = Path(os.environ.get("ITURI_SORTIES", RACINE / "outputs"))
    resultats = charger_resultats(d, a.ids)

    titre = " ".join(a.titre.split())
    if not titre:
        raise Erreur("Le titre est vide.")
    lisible = normaliser(titre)
    base = re.sub(r"[^a-z0-9]+", "-", lisible).strip("-")[:50] or "resultat"
    sortie.mkdir(parents=True, exist_ok=True)
    fichiers = []
    bandeau = "DONNÉES SYNTHÉTIQUES : aucune valeur n'est réelle." if d.source["synthetique"] else "DONNÉES RÉELLES : à vérifier par une personne, ne pas diffuser sans validation."
    md = [f"# {titre}", "", f"**{bandeau}**", ""]
    for identifiant, r in resultats:
        csv_nom = f"{base}-{identifiant}.csv"
        if r["lignes"]:
            colonnes = list(dict.fromkeys(c for l in r["lignes"] for c in l))
            with (sortie / csv_nom).open("w", encoding="utf-8-sig", newline="") as flux:
                ecrivain = csv.DictWriter(flux, fieldnames=colonnes)
                ecrivain.writeheader()
                ecrivain.writerows(r["lignes"])
            fichiers.append(str(sortie / csv_nom))
        md += [f"## Résultat {identifiant}", "", f"- Outil : {r['outil']}",
               f"- Filtres : `{json.dumps(r['filtres'], ensure_ascii=False)}`",
               f"- Source : {r['source']['fichier']} (empreinte {r['source']['sha256'][:12]})", ""]
        if r["avertissements"]:
            md += ["À lire avec ces réserves :", ""] + [f"- {x}" for x in r["avertissements"]] + [""]
        if r["lignes"]:
            md += [f"Tableau : `{csv_nom}` ({len(r['lignes'])} lignes)", ""]
    md_chemin = sortie / f"{base}.md"
    md_chemin.write_text("\n".join(md), encoding="utf-8")
    fichiers.insert(0, str(md_chemin))
    return {"ok": True, "outil": "publier", "fichiers": fichiers, "source": d.source}


# Check of the figures of an answer, adapted from the grounding check of the WFP Chad data assistant
# (wfp_agent/grounding.py). Every number the draft answer states is looked for, at the precision written, among the
# numbers of the stored results it cites. The question is not a source: a number found only there is reported apart.
# A found number is not a proof: it can be found by chance, and the check cannot tell whether it is in the right place.
# Not checked: whole numbers from 0 to 12 (counts, ranks), years (1990 to 2035), dates, week labels (S43),
# result identifiers and fingerprints. A percentage is compared with the stored fraction (5,8 % with 0.058).
DATE_TEXTE = re.compile(r"\b\d{4}-\d{2}-\d{2}(?:T[\d:.]+Z?)?\b")
IDENTIFIANTS = re.compile(r"\br-[0-9a-f]{12}\b|\b[0-9a-f]{12,64}\b")
# French thousands separators: a space, no-break or narrow no-break space before a group of exactly 3 digits.
ESPACES = "[ \u00a0\u202f]"
NOMBRE_TEXTE = re.compile(
    rf"(?<![\w.,])(?P<int>\d{{1,3}}(?:,\d{{3}})+|\d{{1,3}}(?:{ESPACES}\d{{3}})+(?!\d)|\d+)"
    r"(?:(?P<sep>[.,])(?P<dec>\d+))?(?![\w])"
    r"(?:\s*(?P<echelle>milliards?|billions?|bn|millions?|mn|M)\b)?(?:\s*(?P<pct>%))?"
)
ECHELLES = {"milliard": 1e9, "milliards": 1e9, "billion": 1e9, "billions": 1e9, "bn": 1e9,
            "million": 1e6, "millions": 1e6, "mn": 1e6, "M": 1e6}
# Stated by the tool's own wording rather than by a table: rates are per 100 000 inhabitants.
CONSTANTES = (100000.0,)


def candidats(m: re.Match) -> list[tuple[float, float]]:
    """The values a written number can mean, each with the rounding tolerance of how it is written.
    "17,255" may be 17255 or (in French) 17.255; both are tried."""
    partie_entiere, sep, dec = re.sub(ESPACES, "", m["int"]), m["sep"], m["dec"]
    echelle = ECHELLES.get(m["echelle"] or "", 1.0)
    sortie = []
    if "," in partie_entiere:
        sortie.append((float(partie_entiere.replace(",", "")), 0.5))
        if partie_entiere.count(",") == 1 and not sep:
            a, b = partie_entiere.split(",")
            sortie.append((float(f"{a}.{b}"), 0.5 * 10 ** -len(b)))
    else:
        sortie.append((float(partie_entiere), 0.5))
    if sep and dec:
        base = float(partie_entiere.replace(",", ""))
        sortie = [(float(f"{int(base)}.{dec}"), 0.5 * 10 ** -len(dec))]
        if sep == "," and len(dec) == 3 and "," not in partie_entiere:
            sortie.append((float(partie_entiere + dec), 0.5))
    if m["pct"]:
        echelle /= 100
    return [(v * echelle, tol * echelle) for v, tol in sortie]


def nombres_du_texte(texte: str) -> list[tuple[str, list[tuple[float, float]], bool]]:
    texte = IDENTIFIANTS.sub(" ", DATE_TEXTE.sub(" ", texte or ""))
    return [(m.group(0).strip(), candidats(m), bool(m["pct"])) for m in NOMBRE_TEXTE.finditer(texte)]


def non_controle(cands: list[tuple[float, float]], pourcentage: bool) -> bool:
    v, tol = cands[0]
    return not pourcentage and tol >= 0.5 and v == int(v) and (0 <= v <= 12 or 1990 <= v <= 2035)


class Valeurs:
    """The numbers an answer may state, read from the values of stored results (and the numbers in their texts)."""

    def __init__(self, objets: list[Any], constantes: tuple[float, ...] = ()) -> None:
        valeurs = set(constantes)
        pile = list(objets)
        while pile:
            x = pile.pop()
            if isinstance(x, dict):
                pile.extend(x.values())
            elif isinstance(x, list):
                pile.extend(x)
            elif isinstance(x, bool) or x is None:
                continue
            elif isinstance(x, (int, float)):
                valeurs.add(abs(float(x)))
            elif isinstance(x, str):
                valeurs.update(abs(v) for _, cands, _ in nombres_du_texte(x) for v, _ in cands)
        self.valeurs = sorted(valeurs)

    def contient(self, valeur: float, tol: float) -> bool:
        valeur = abs(valeur)
        i = bisect.bisect_left(self.valeurs, valeur - tol - 1e-9)
        return i < len(self.valeurs) and self.valeurs[i] <= valeur + tol + 1e-9


def verifier_chiffres(texte: str, charges: list[dict[str, Any]], question: str = "") -> dict[str, Any]:
    sources, dans_question = Valeurs(charges, CONSTANTES), Valeurs([question])
    controles, non_verifies, de_la_question = 0, [], []
    for ecrit, cands, pourcentage in nombres_du_texte(texte):
        if non_controle(cands, pourcentage):
            continue
        controles += 1
        if any(sources.contient(v, tol) for v, tol in cands):
            continue
        liste = de_la_question if any(dans_question.contient(v, tol) for v, tol in cands) else non_verifies
        if ecrit not in liste:
            liste.append(ecrit)
    return {"chiffres_controles": controles, "non_verifies": non_verifies,
            "repris_de_la_question_non_verifies": de_la_question, "tous_verifies": not non_verifies}


def verifier(d: Donnees, a: argparse.Namespace) -> dict[str, Any]:
    """Checks the figures of a draft answer against the stored results it cites. Writes nothing."""
    if not a.texte.strip():
        raise Erreur("Le texte à vérifier est vide : passer la réponse complète avec --texte.")
    resultats = charger_resultats(d, a.ids)
    return {
        "ok": True, "outil": "verifier", "ids": [i for i, _ in resultats], "source": d.source,
        **verifier_chiffres(a.texte, [r for _, r in resultats], a.question or ""),
        "note": "Chiffre trouvé ne veut pas dire chiffre juste : il peut l'être par hasard ou être mal placé. "
                "Non contrôlés : entiers de 0 à 12, années, dates, semaines écrites S43, identifiants. "
                "Un chiffre repris de la question n'est pas vérifié.",
    }


def analyseur() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__)
    sous = p.add_subparsers(dest="commande", required=True)

    c = sous.add_parser("catalogue", help="Zones, maladies et semaines disponibles")
    c.add_argument("--chercher")
    c.set_defaults(fonction=catalogue)

    c = sous.add_parser("serie", help="Cas, décès et taux par semaine")
    c.add_argument("--maladie", required=True)
    c.add_argument("--zone", action="extend", nargs="+", help="Une ou plusieurs zones ; absent : province")
    c.add_argument("--de", type=int)
    c.add_argument("--a", type=int)
    c.set_defaults(fonction=serie)

    c = sous.add_parser("classement", help="Zones les plus touchées sur une période")
    c.add_argument("--maladie", required=True)
    c.add_argument("--de", type=int)
    c.add_argument("--a", type=int)
    c.add_argument("--top", type=int, default=10)
    c.add_argument("--mesure", choices=["cas", "taux"], default="cas")
    c.set_defaults(fonction=classement)

    c = sous.add_parser("situation", help="Vue d'une semaine : maladies, évolutions, alertes, ruptures")
    c.add_argument("--semaine", type=int)
    c.set_defaults(fonction=situation)

    c = sous.add_parser("qualite", help="Rapportage, ruptures, conflits et journal de nettoyage")
    c.add_argument("--semaine", type=int)
    c.add_argument("--zone")
    c.set_defaults(fonction=qualite)

    c = sous.add_parser("publier", help="Écrit un tableau et ses sources depuis des résultats enregistrés")
    c.add_argument("--ids", nargs="+", required=True)
    c.add_argument("--titre", required=True)
    c.set_defaults(fonction=publier)

    c = sous.add_parser("verifier", help="Vérifie les chiffres d'un brouillon de réponse contre des résultats enregistrés")
    c.add_argument("--ids", nargs="+", required=True)
    c.add_argument("--texte", required=True, help="La réponse complète, telle qu'elle sera donnée")
    c.add_argument("--question", help="La question posée : ses chiffres sont signalés à part, jamais comptés comme vérifiés")
    c.set_defaults(fonction=verifier)
    return p


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    args = analyseur().parse_args()
    try:
        # An agreement file selects real data. If it is invalid, the tool refuses: it never falls back silently.
        defaut = RACINE / "data" / ("reelles" if chemin_accord().is_file() else "synthetic")
        dossier = Path(os.environ.get("ITURI_DONNEES", defaut))
        resultat = args.fonction(Donnees(dossier), args)
    except Erreur as exc:
        print(json.dumps({"ok": False, "erreur": str(exc)}, ensure_ascii=False))
        return 2
    print(json.dumps(resultat, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
