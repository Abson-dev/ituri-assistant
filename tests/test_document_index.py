"""references/build_document_index.py on a tiny invented collection: .txt fixtures with page markers, and minimal PDFs
written by hand (text, image-only, encrypted). No real document, no network."""
import contextlib
import csv
import hashlib
import importlib.util
import io
import sqlite3
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("build_document_index", REPO / "references" / "build_document_index.py")
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)
sys.path.insert(0, str(REPO / "evals" / "essai_a_blanc"))
import documents_inventes  # noqa: E402


def pdf(pages: list[str]) -> bytes:
    """A minimal PDF, one line of Helvetica text per page (an empty string gives a page without text, like a scan)."""
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>",
            f"<< /Type /Pages /Kids [{' '.join(f'{4 + 2 * i} 0 R' for i in range(len(pages)))}] /Count {len(pages)} >>".encode(),
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"]
    for i, text in enumerate(pages):
        stream = f"BT /F1 11 Tf 40 720 Td ({text}) Tj ET".encode("cp1252") if text else b""
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> "
                    f"/Contents {5 + 2 * i} 0 R >>".encode())
        objs.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
    out, offsets = b"%PDF-1.4\n", []
    for k, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % k + o + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offsets)
    return out + b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)


def add_document(folder: Path, ident: str, name: str, body: bytes | None, sha: str | None = None, language="en") -> None:
    """Appends a row to the manifest of folder (and writes the file unless body is None)."""
    if body is not None:
        (folder / "files" / name).write_bytes(body)
    with (folder / "manifest.csv").open("a", encoding="utf-8", newline="") as f:
        row = {c: "" for c in documents_inventes.COLONNES}
        row.update(id=ident, file=f"files/{name}", title=f"Test {ident}", organisation="Test org", year="2024", language=language,
                   sha256=sha if sha is not None else hashlib.sha256(body or b"").hexdigest())
        csv.DictWriter(f, fieldnames=documents_inventes.COLONNES).writerow(row)


@pytest.fixture
def corpus(tmp_path):
    return documents_inventes.ecrire_corpus(tmp_path / "corpus")


def index_rows(index, sql, *args):
    with contextlib.closing(sqlite3.connect(index)) as con:
        return con.execute(sql, args).fetchall()


def test_the_fixture_collection_is_indexed_page_by_page(corpus, tmp_path):
    index = tmp_path / "index.sqlite"
    out = build.construire(corpus, index)
    assert out["etat"] == "construit" and out["documents"] == 3 and not out["ignores"]
    pages = index_rows(index, "SELECT doc_id, page, langue, organisation, annee, titre FROM passages ORDER BY doc_id, page")
    assert [(d, p) for d, p, *_ in pages] == [("FIX01", 1), ("FIX01", 2), ("FIX01", 3), ("FIX02", 1), ("FIX02", 2), ("FIX03", 1), ("FIX03", 2)]
    assert pages[3][2:5] == ("en", "WHO Regional Office for Africa", 2019)
    meta = dict(index_rows(index, "SELECT cle, valeur FROM meta"))
    assert meta["construit_le"] and meta["documents"] == "3" and meta["passages"] == "7"
    assert meta["empreinte_manifeste"] == build.empreinte_manifeste(build.lire_manifeste(corpus / "manifest.csv"))


def test_accents_do_not_matter(corpus, tmp_path):
    index = tmp_path / "index.sqlite"
    build.construire(corpus, index)
    for query in ("letalite", "LÉTALITÉ", "completude"):
        assert index_rows(index, "SELECT doc_id FROM passages WHERE passages MATCH ?", query), query


def test_the_build_is_idempotent_and_follows_the_manifest(corpus, tmp_path):
    index = tmp_path / "index.sqlite"
    first = build.construire(corpus, index)
    again = build.construire(corpus, index)
    assert again["etat"].startswith("à jour") and again["construit_le"] == first["construit_le"]
    assert build.construire(corpus, index, force=True)["etat"] == "construit"
    add_document(corpus, "NEW1", "new1.txt", b"[page 1]\nA new document about cholera surveillance in health zones.\n")
    changed = build.construire(corpus, index)
    assert changed["etat"] == "construit" and changed["documents"] == 4
    assert not list(tmp_path.glob("*.construction"))


def test_missing_changed_scanned_and_encrypted_files_are_skipped_and_listed(corpus, tmp_path):
    pypdf = pytest.importorskip("pypdf")
    add_document(corpus, "PDF1", "text.pdf", pdf(["Case fatality rate in Ituri health zones: deaths divided by cases."]))
    add_document(corpus, "SCAN", "scan.pdf", pdf(["", ""]))
    writer = pypdf.PdfWriter(clone_from=io.BytesIO(pdf(["Secret text of an encrypted document."])))
    writer.encrypt("a password", algorithm="RC4-128")
    locked = io.BytesIO()
    writer.write(locked)
    add_document(corpus, "LOCK", "locked.pdf", locked.getvalue())
    add_document(corpus, "GONE", "gone.pdf", None, sha="")
    add_document(corpus, "DIFF", "diff.txt", b"[page 1]\nSome text long enough to be indexed if it were allowed.\n", sha="0" * 64)
    out = build.construire(corpus, tmp_path / "index.sqlite")
    why = {x["id"]: x["raison"] for x in out["ignores"]}
    assert set(why) == {"SCAN", "LOCK", "GONE", "DIFF"}
    assert "pas de texte" in why["SCAN"] and "chiffré" in why["LOCK"] and "absent" in why["GONE"] and "SHA-256" in why["DIFF"]
    assert out["documents"] == 4
    text = index_rows(tmp_path / "index.sqlite", "SELECT texte FROM passages WHERE doc_id = 'PDF1'")
    assert text and "Case fatality rate" in text[0][0]
    listed = dict(index_rows(tmp_path / "index.sqlite", "SELECT id, indexe FROM documents"))
    assert listed["PDF1"] == 1 and listed["SCAN"] == 0 and len(listed) == 8


def test_passages_stay_within_a_page_with_a_small_overlap():
    sentences = " ".join(f"Phrase numéro {i} sur la surveillance des maladies à déclaration obligatoire en Ituri." for i in range(80))
    passages = build.decouper(sentences)
    assert len(passages) >= 4
    assert all(900 <= len(p) <= build.PASSAGE_MAX + build.RECOUVREMENT + 10 for p in passages[:-1])
    for a, b in zip(passages, passages[1:], strict=False):
        assert b[:40] in a, "each passage starts with the end of the previous one"
    assert build.decouper("Court.") == [] and build.decouper("x" * 100) == ["x" * 100]
    assert all(len(p) <= build.PASSAGE_MAX + build.RECOUVREMENT + 10 for p in build.decouper("mot " * 2000))


def test_text_is_cleaned():
    assert build.nettoyer("surveil-\nlance  de­la ﬁèvre\x00") == "surveillance dela fièvre"
    assert build.nettoyer("a\n\n  b\tc") == "a b c"


def test_txt_fixture_pages(tmp_path):
    path = tmp_path / "doc.txt"
    path.write_text("intro\n[page 2]\nB\n[page 3]\nC\n", encoding="utf-8")
    assert [(n, t.strip()) for n, t in build.pages_texte(path)] == [(1, "intro"), (2, "B"), (3, "C")]
