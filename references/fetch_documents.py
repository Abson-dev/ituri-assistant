#!/usr/bin/env python3
"""Download the reference documents listed in the manifest (references/manifest.csv by default).

    python -I references/fetch_documents.py [--documents FOLDER] [--manifest FILE] [--delai SECONDS]

Each PDF goes to FOLDER/files/ (FOLDER: --documents, else ITURI_AGENT_DOCS, else references/, whose files/ Git
ignores). A file already present with the SHA-256 of the manifest is skipped. A download is kept only if it is a PDF
whose size and SHA-256 match the manifest. robots.txt is respected (urllib.robotparser): a URL it disallows, or whose
robots.txt cannot be read, is not fetched and is listed with its link for manual download. The User-Agent is generic
and carries no personal data. Standard library only. The PDFs are never committed: many do not allow redistribution.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
from collections.abc import Callable
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
USER_AGENT = "reference-document-fetcher/1.0"
TIMEOUT = 60
# The manifest gives the size in kB, rounded: a download may differ by this share before it is refused.
TOLERANCE_TAILLE = 0.02
MAX_OCTETS = 200 * 1024 * 1024

# An opener takes (url, headers) and returns (HTTP status, body bytes). Tests pass a fake one: no network in CI.
Ouvreur = Callable[[str, dict[str, str]], tuple[int, bytes]]


def ouvreur_reseau(url: str, entetes: dict[str, str]) -> tuple[int, bytes]:
    requete = urllib.request.Request(url, headers=entetes)
    try:
        with urllib.request.urlopen(requete, timeout=TIMEOUT) as reponse:  # noqa: S310 (URLs of the manifest only)
            return reponse.status, reponse.read(MAX_OCTETS + 1)
    except urllib.error.HTTPError as e:
        return e.code, b""


def dossier_documents(argument: str | None = None) -> Path:
    return Path(argument or os.environ.get("ITURI_AGENT_DOCS") or RACINE / "references")


def lire_manifeste(chemin: Path) -> list[dict[str, str]]:
    with chemin.open(encoding="utf-8", newline="") as flux:
        return list(csv.DictReader(flux))


def sha256(chemin: Path) -> str:
    h = hashlib.sha256()
    with chemin.open("rb") as flux:
        for bloc in iter(lambda: flux.read(1 << 20), b""):
            h.update(bloc)
    return h.hexdigest()


class Robots:
    """robots.txt of each site, read once. Missing (404 and other 4xx but 401 and 403): everything allowed. 401, 403,
    a server error or no answer: nothing allowed, as crawlers usually do."""

    def __init__(self, ouvreur: Ouvreur) -> None:
        self.ouvreur = ouvreur
        self.sites: dict[str, urllib.robotparser.RobotFileParser | bool] = {}

    def permis(self, url: str) -> bool:
        p = urllib.parse.urlsplit(url)
        site = f"{p.scheme}://{p.netloc}"
        if site not in self.sites:
            try:
                statut, corps = self.ouvreur(site + "/robots.txt", {"User-Agent": USER_AGENT})
            except (OSError, ValueError):
                statut, corps = 0, b""
            if statut == 200:
                lecteur = urllib.robotparser.RobotFileParser()
                lecteur.parse(corps.decode("utf-8", errors="replace").splitlines())
                self.sites[site] = lecteur
            else:
                self.sites[site] = 400 <= statut < 500 and statut not in (401, 403)
        regle = self.sites[site]
        return regle if isinstance(regle, bool) else regle.can_fetch(USER_AGENT, url)


def taille_attendue(ligne: dict[str, str]) -> int | None:
    try:
        return int(float(ligne.get("size_kb") or "")) * 1024
    except ValueError:
        return None


def recuperer(lignes: list[dict[str, str]], dossier: Path, ouvreur: Ouvreur = ouvreur_reseau, delai: float = 2.0,
              attendre: Callable[[float], None] = time.sleep) -> dict[str, list]:
    """Fetch the documents of the manifest into dossier/files. Returns what was done, by outcome."""
    bilan: dict[str, list] = {"presents": [], "telecharges": [], "a_telecharger_a_la_main": [], "refuses": []}
    robots = Robots(ouvreur)
    premier = True
    for ligne in lignes:
        ident, fichier, url = ligne.get("id", ""), ligne.get("file", ""), (ligne.get("url") or "").strip()
        nom = Path(fichier).name
        if not nom or Path(fichier).is_absolute() or ".." in Path(fichier).parts:
            bilan["refuses"].append({"id": ident, "raison": "nom de fichier invalide dans le manifeste"})
            continue
        cible = dossier / "files" / nom
        attendu = (ligne.get("sha256") or "").strip().lower()
        if cible.is_file() and (not attendu or sha256(cible) == attendu):
            bilan["presents"].append(ident)
            continue
        manuel = {"id": ident, "fichier": nom, "url": url, "page": ligne.get("landing_page", "")}
        if not url.startswith(("https://", "http://")):
            bilan["a_telecharger_a_la_main"].append({**manuel, "raison": "pas d'URL de téléchargement"})
            continue
        if not robots.permis(url):
            bilan["a_telecharger_a_la_main"].append({**manuel, "raison": "refusé par robots.txt"})
            continue
        if not premier:
            attendre(delai)
        premier = False
        try:
            statut, corps = ouvreur(url, {"User-Agent": USER_AGENT, "Accept": "application/pdf"})
        except (OSError, ValueError) as e:
            bilan["a_telecharger_a_la_main"].append({**manuel, "raison": f"téléchargement impossible ({type(e).__name__})"})
            continue
        raison = None
        if statut != 200:
            raison = f"réponse HTTP {statut}"
        elif len(corps) > MAX_OCTETS:
            raison = "fichier trop gros"
        elif not corps.startswith(b"%PDF"):
            raison = "le fichier reçu n'est pas un PDF"
        elif attendu and hashlib.sha256(corps).hexdigest() != attendu:
            raison = "SHA-256 différent du manifeste (document modifié en ligne ?)"
        elif (taille := taille_attendue(ligne)) and abs(len(corps) - taille) > max(2048, TOLERANCE_TAILLE * taille):
            raison = "taille différente du manifeste"
        if raison:
            bilan["a_telecharger_a_la_main"].append({**manuel, "raison": raison})
            continue
        cible.parent.mkdir(parents=True, exist_ok=True)
        provisoire = cible.with_suffix(cible.suffix + ".part")
        provisoire.write_bytes(corps)
        provisoire.replace(cible)
        bilan["telecharges"].append(ident)
    return bilan


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--documents", help="Folder that receives files/ (default: ITURI_AGENT_DOCS, else references/)")
    p.add_argument("--manifest", type=Path, help="Manifest (default: manifest.csv of the folder, else references/manifest.csv)")
    p.add_argument("--delai", type=float, default=2.0, help="Seconds between two downloads")
    a = p.parse_args(argv)
    dossier = dossier_documents(a.documents)
    manifeste = a.manifest or (dossier / "manifest.csv" if (dossier / "manifest.csv").is_file() else RACINE / "references" / "manifest.csv")
    bilan = recuperer(lire_manifeste(manifeste), dossier, delai=a.delai)
    print(json.dumps({"dossier": str(dossier), **{k: v if k in ("a_telecharger_a_la_main", "refuses") else len(v) for k, v in bilan.items()}},
                     ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
