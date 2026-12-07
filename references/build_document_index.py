#!/usr/bin/env python3
"""Build the search index of the reference documents (SQLite FTS5), read by the skill's engine and the web app.

    python -I references/build_document_index.py [--documents FOLDER] [--index FILE] [--force]

FOLDER (--documents, else ITURI_AGENT_DOCS, else references/) holds manifest.csv and files/. The index goes to
--index, else ITURI_INDEX_DOCUMENTS, else data/documents/index_documents.sqlite (ignored by Git). Neither the PDFs nor
their text are ever committed.

For each document of the manifest: the file must exist and match the manifest's SHA-256; its text is extracted page by
page (pypdf), cleaned, and split into passages of about 1,000 to 1,500 characters within a page, with a small overlap.
Encrypted files, files without extractable text (scanned images) and missing or changed files are skipped and listed.
The index records its build date, a fingerprint of the manifest and the number of documents and passages. Idempotent:
an index built from the same manifest and the same files is left as it is (--force rebuilds it).

Test fixtures may be .txt files instead of PDFs: their pages are separated by lines "[page N]". pypdf is imported only
for PDFs, so the fixtures need nothing but the standard library. Run with python -I: the documents are untrusted input.
"""
from __future__ import annotations

import argparse
import contextlib
import csv
import datetime as dt
import hashlib
import importlib.util
import json
import logging
import os
import re
import sqlite3
import sys
import time
import unicodedata
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
MOTEUR = RACINE / ".claude" / "skills" / "ituri-surveillance" / "scripts" / "ituri.py"
VERSION_CONSTRUCTEUR = 1
PASSAGE_MIN, PASSAGE_MAX, RECOUVREMENT = 1000, 1500, 150
# Shorter text is not worth a passage (page numbers, running heads).
TEXTE_MIN = 40
# A document with less text than this per page on average is taken as scanned images.
CARACTERES_PAR_PAGE_MIN = 25
MARQUE_PAGE = re.compile(r"^\[page (\d+)\]\s*$", re.M)


def charger_moteur():
    """The engine of the skill, for the index location and schema: one definition for the builder and the reader."""
    spec = importlib.util.spec_from_file_location("ituri_moteur_index", MOTEUR)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Ignore(Exception):
    """A document that cannot be indexed, with the reason."""


def sha256(chemin: Path) -> str:
    h = hashlib.sha256()
    with chemin.open("rb") as flux:
        for bloc in iter(lambda: flux.read(1 << 20), b""):
            h.update(bloc)
    return h.hexdigest()


def lire_manifeste(chemin: Path) -> list[dict[str, str]]:
    with chemin.open(encoding="utf-8", newline="") as flux:
        return list(csv.DictReader(flux))


def empreinte_manifeste(lignes: list[dict[str, str]]) -> str:
    """SHA-256 of the manifest's content (rows and columns), so line endings or quoting do not change it."""
    return hashlib.sha256(json.dumps(lignes, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def nettoyer(texte: str) -> str:
    t = unicodedata.normalize("NFKC", texte or "").replace("­", "")
    t = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", " ", t)
    # A word cut at the end of a line ("surveil-\nlance") is joined; a hyphenated compound keeps a hyphen only if the
    # next line starts with a capital, which is rare. Then all white space becomes single spaces.
    t = re.sub(r"(?<=[^\W\d_])-\s*\n\s*(?=[a-zà-ÿ])", "", t)
    return re.sub(r"\s+", " ", t).strip()


def decouper(texte: str) -> list[str]:
    """Passages of about PASSAGE_MIN to PASSAGE_MAX characters, cut between sentences, each starting with the last
    words of the previous one (about RECOUVREMENT characters)."""
    if len(texte) < TEXTE_MIN:
        return []
    if len(texte) <= PASSAGE_MAX:
        return [texte]
    morceaux = []
    for phrase in re.split(r"(?<=[.!?;:])\s+", texte):
        while len(phrase) > PASSAGE_MAX:
            coupe = phrase.rfind(" ", PASSAGE_MAX // 2, PASSAGE_MAX)
            coupe = coupe if coupe > 0 else PASSAGE_MAX
            morceaux.append(phrase[:coupe].strip())
            phrase = phrase[coupe:].strip()
        if phrase:
            morceaux.append(phrase)
    passages, courant, debut = [], "", ""
    for m in morceaux:
        if courant != debut and len(courant) + 1 + len(m) > PASSAGE_MAX:
            passages.append(courant)
            courant = debut = queue(courant)
        courant = f"{courant} {m}".strip()
        if len(courant) >= PASSAGE_MIN:
            passages.append(courant)
            courant = debut = queue(courant)
    if courant != debut and len(courant) - len(debut) >= TEXTE_MIN:
        passages.append(courant)
    return passages


def queue(passage: str) -> str:
    """The last words of a passage, about RECOUVREMENT characters, to start the next one."""
    fin = passage[-RECOUVREMENT:]
    return fin[fin.find(" ") + 1:] if " " in fin else fin


def pages_texte(chemin: Path) -> list[tuple[int, str]]:
    """Pages of a .txt fixture, separated by lines "[page N]"."""
    brut = chemin.read_text(encoding="utf-8")
    morceaux = MARQUE_PAGE.split(brut)
    pages = [(1, morceaux[0])] if morceaux[0].strip() else []
    pages += [(int(n), t) for n, t in zip(morceaux[1::2], morceaux[2::2], strict=True)]
    return pages


def pages_pdf(chemin: Path) -> list[tuple[int, str]]:
    try:
        from pypdf import PdfReader
    except ImportError as e:
        raise SystemExit("pypdf est requis pour lire les PDF : pip install -r requirements.txt") from e
    # pypdf logs a warning for every small defect of a file it still reads (fonts, xref): only errors are shown.
    logging.getLogger("pypdf").setLevel(logging.ERROR)
    try:
        lecteur = PdfReader(str(chemin))
        if lecteur.is_encrypted and not lecteur.decrypt(""):
            raise Ignore("PDF chiffré (mot de passe requis)")
        pages = []
        for i, page in enumerate(lecteur.pages, start=1):
            try:
                pages.append((i, page.extract_text() or ""))
            except Exception:  # one unreadable page does not stop the document
                pages.append((i, ""))
        return pages
    except Ignore:
        raise
    except Exception as e:  # pypdf raises many kinds of errors on damaged or encrypted files
        if "crypt" in f"{type(e).__name__} {e}".lower():
            raise Ignore("PDF chiffré (déchiffrement impossible)") from e
        raise Ignore(f"PDF illisible ({type(e).__name__})") from e


def extraire(chemin: Path) -> list[tuple[int, str]]:
    """Cleaned text of each page. Ignore if the document has no extractable text."""
    brutes = pages_texte(chemin) if chemin.suffix.lower() == ".txt" else pages_pdf(chemin)
    pages = [(n, nettoyer(t)) for n, t in brutes]
    if sum(len(t) for _, t in pages) < CARACTERES_PAR_PAGE_MIN * max(1, len(pages)):
        raise Ignore("pas de texte extractible (PDF image ?)")
    return pages


def entier(valeur: str) -> int | None:
    try:
        return int(float(valeur))
    except (TypeError, ValueError):
        return None


def construire(documents: Path, index: Path, force: bool = False, moteur=None) -> dict:
    """Build (or keep) the index. Returns the summary printed by the command."""
    moteur = moteur or charger_moteur()
    if not moteur.fts5_disponible():
        raise SystemExit("SQLite sans FTS5 dans ce Python : la recherche documentaire est impossible.")
    debut = time.monotonic()
    manifeste = documents / "manifest.csv"
    if not manifeste.is_file():
        raise SystemExit(f"Manifeste introuvable : {manifeste}")
    lignes = lire_manifeste(manifeste)
    empreinte = empreinte_manifeste(lignes)
    ignores, a_indexer = [], []
    for ligne in lignes:
        fichier = ligne.get("file", "")
        chemin = documents / fichier
        if not fichier or Path(fichier).is_absolute() or ".." in Path(fichier).parts:
            ignores.append({"id": ligne.get("id", ""), "fichier": fichier, "raison": "nom de fichier invalide"})
        elif not chemin.is_file():
            ignores.append({"id": ligne["id"], "fichier": fichier, "raison": "fichier absent (lancer fetch_documents.py)"})
        else:
            attendu = (ligne.get("sha256") or "").strip().lower()
            reel = sha256(chemin)
            if attendu and reel != attendu:
                ignores.append({"id": ligne["id"], "fichier": fichier, "raison": "SHA-256 différent du manifeste"})
            else:
                a_indexer.append((ligne, chemin, reel))
    entrees = hashlib.sha256(json.dumps([VERSION_CONSTRUCTEUR, moteur.VERSION_SCHEMA_DOCUMENTS, empreinte,
                                         [(x["id"], h) for x, _, h in a_indexer]]).encode()).hexdigest()
    if index.is_file() and not force:
        try:
            with contextlib.closing(sqlite3.connect(index)) as con:
                meta = dict(con.execute("SELECT cle, valeur FROM meta"))
        except sqlite3.Error:
            meta = {}
        if meta.get("empreinte_entrees") == entrees:
            return {"index": str(index), "etat": "à jour (rien à refaire ; --force pour reconstruire)", **resume(meta)}

    index.parent.mkdir(parents=True, exist_ok=True)
    provisoire = index.with_name(index.name + ".construction")
    provisoire.unlink(missing_ok=True)
    con = sqlite3.connect(provisoire)
    try:
        con.executescript(f"""
            CREATE TABLE meta (cle TEXT PRIMARY KEY, valeur TEXT);
            CREATE TABLE documents (id TEXT PRIMARY KEY, fichier TEXT, titre TEXT, organisation TEXT, type_organisation TEXT,
                annee INTEGER, langue TEXT, type_document TEXT, themes TEXT, url TEXT, page_accueil TEXT, licence TEXT,
                pages INTEGER, passages INTEGER, indexe INTEGER, raison TEXT);
            CREATE VIRTUAL TABLE passages USING fts5(doc_id UNINDEXED, page UNINDEXED, langue UNINDEXED,
                organisation UNINDEXED, annee UNINDEXED, titre, texte, tokenize='{moteur.TOKENISEUR_DOCUMENTS}');
        """)
        raisons = {x["id"]: x["raison"] for x in ignores}
        n_passages, indexes = 0, 0
        for ligne, chemin, _ in a_indexer:
            try:
                pages = extraire(chemin)
            except Ignore as e:
                raisons[ligne["id"]] = str(e)
                ignores.append({"id": ligne["id"], "fichier": ligne["file"], "raison": str(e)})
                continue
            lignes_passages = [(ligne["id"], n, ligne.get("language", ""), ligne.get("organisation", ""), entier(ligne.get("year")),
                                ligne.get("title", ""), p) for n, texte in pages for p in decouper(texte)]
            con.executemany("INSERT INTO passages VALUES (?, ?, ?, ?, ?, ?, ?)", lignes_passages)
            n_passages += len(lignes_passages)
            indexes += 1
            raisons[ligne["id"]] = None
            ligne["_passages"] = str(len(lignes_passages))
        con.executemany("INSERT INTO documents VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", [
            (x.get("id"), x.get("file"), x.get("title"), x.get("organisation"), x.get("org_type"), entier(x.get("year")),
             x.get("language"), x.get("doc_type"), x.get("topics"), x.get("url"), x.get("landing_page"), x.get("licence"),
             entier(x.get("pages")), entier(x.get("_passages", "0")), int(raisons.get(x.get("id")) is None), raisons.get(x.get("id")))
            for x in lignes])
        meta = {"version_schema": str(moteur.VERSION_SCHEMA_DOCUMENTS), "version_constructeur": str(VERSION_CONSTRUCTEUR),
                "construit_le": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"), "empreinte_manifeste": empreinte,
                "empreinte_entrees": entrees, "documents_manifeste": str(len(lignes)), "documents": str(indexes),
                "passages": str(n_passages), "ignores": json.dumps(ignores, ensure_ascii=False)}
        con.executemany("INSERT INTO meta VALUES (?, ?)", meta.items())
        con.commit()
        con.execute("INSERT INTO passages(passages) VALUES ('optimize')")
        con.commit()
    finally:
        con.close()
    os.replace(provisoire, index)
    return {"index": str(index), "etat": "construit", **resume(meta), "duree_s": round(time.monotonic() - debut, 1),
            "taille_mo": round(index.stat().st_size / 1e6, 1)}


def resume(meta: dict) -> dict:
    return {"construit_le": meta.get("construit_le"), "empreinte_manifeste": (meta.get("empreinte_manifeste") or "")[:12],
            "documents_manifeste": entier(meta.get("documents_manifeste")), "documents": entier(meta.get("documents")),
            "passages": entier(meta.get("passages")), "ignores": json.loads(meta.get("ignores") or "[]")}


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    moteur = charger_moteur()
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--documents", type=Path, help="Folder with manifest.csv and files/ (default: ITURI_AGENT_DOCS, else references/)")
    p.add_argument("--index", type=Path, help="Index file (default: ITURI_INDEX_DOCUMENTS, else data/documents/index_documents.sqlite)")
    p.add_argument("--force", action="store_true", help="Rebuild even if the index is up to date")
    a = p.parse_args(argv)
    bilan = construire(a.documents or moteur.dossier_documents(), a.index or moteur.chemin_index_documents(), a.force, moteur)
    for x in bilan["ignores"]:
        print(f"Ignoré : {x['id']} ({x['fichier']}) : {x['raison']}", file=sys.stderr)
    print(json.dumps(bilan, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
