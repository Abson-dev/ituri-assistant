"""references/fetch_documents.py with a fake opener: no network. robots.txt is respected, files already present are
skipped, and a download is kept only if it is a PDF whose size and SHA-256 match the manifest."""
import hashlib
import importlib.util
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("fetch_documents", REPO / "references" / "fetch_documents.py")
fetch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fetch)

PDF = b"%PDF-1.4\n" + b"x" * 5000 + b"\n%%EOF\n"


def row(ident, url, body=PDF, **kw):
    return {"id": ident, "file": f"files/{ident.lower()}.pdf", "url": url, "landing_page": "https://example.org/page",
            "sha256": hashlib.sha256(body).hexdigest(), "size_kb": str(len(body) // 1024), **kw}


class FakeWeb:
    """robots.txt and files by URL; records every request and its headers."""

    def __init__(self, pages):
        self.pages, self.asked = pages, []

    def __call__(self, url, headers):
        self.asked.append((url, headers))
        if url not in self.pages:
            return 404, b""
        page = self.pages[url]
        if isinstance(page, Exception):
            raise page
        return page


def run(rows, web, folder):
    waits = []
    out = fetch.recuperer(rows, folder, ouvreur=web, delai=1.5, attendre=waits.append)
    return out, waits


def test_downloads_checks_and_keeps_a_matching_pdf(tmp_path):
    web = FakeWeb({"https://a.org/robots.txt": (200, b"User-agent: *\nDisallow: /private/\n"), "https://a.org/doc.pdf": (200, PDF)})
    out, _ = run([row("D1", "https://a.org/doc.pdf")], web, tmp_path)
    assert out["telecharges"] == ["D1"] and (tmp_path / "files" / "d1.pdf").read_bytes() == PDF
    assert all(h["User-Agent"] == fetch.USER_AGENT for _, h in web.asked)
    assert "@" not in fetch.USER_AGENT and not list((tmp_path / "files").glob("*.part"))


def test_robots_txt_is_respected_and_the_link_is_listed(tmp_path):
    web = FakeWeb({"https://a.org/robots.txt": (200, b"User-agent: *\nDisallow: /private/\n"), "https://a.org/private/doc.pdf": (200, PDF)})
    out, _ = run([row("D1", "https://a.org/private/doc.pdf")], web, tmp_path)
    assert [u for u, _ in web.asked] == ["https://a.org/robots.txt"], "a disallowed URL is never requested"
    manual = out["a_telecharger_a_la_main"]
    assert manual[0]["url"] == "https://a.org/private/doc.pdf" and "robots.txt" in manual[0]["raison"] and manual[0]["page"]


@pytest.mark.parametrize(("robots", "allowed"), [((404, b""), True), ((403, b""), False), ((503, b""), False), (OSError("down"), False)])
def test_a_missing_robots_txt_allows_but_a_refused_or_unreachable_one_does_not(tmp_path, robots, allowed):
    web = FakeWeb({"https://a.org/robots.txt": robots, "https://a.org/doc.pdf": (200, PDF)})
    out, _ = run([row("D1", "https://a.org/doc.pdf")], web, tmp_path)
    assert (out["telecharges"] == ["D1"]) is allowed


def test_robots_txt_is_read_once_per_site_and_downloads_are_spaced(tmp_path):
    other = PDF + b"2"
    web = FakeWeb({"https://a.org/robots.txt": (200, b""), "https://a.org/1.pdf": (200, PDF), "https://a.org/2.pdf": (200, other)})
    out, waits = run([row("D1", "https://a.org/1.pdf"), row("D2", "https://a.org/2.pdf", other)], web, tmp_path)
    assert out["telecharges"] == ["D1", "D2"] and waits == [1.5]
    assert [u for u, _ in web.asked].count("https://a.org/robots.txt") == 1


@pytest.mark.parametrize(("body", "manifest_body", "why"), [
    (PDF + b"changed", PDF, "SHA-256"),
    (b"<html>not a pdf</html>", PDF, "pas un PDF"),
])
def test_a_download_that_does_not_match_is_not_kept(tmp_path, body, manifest_body, why):
    web = FakeWeb({"https://a.org/robots.txt": (404, b""), "https://a.org/doc.pdf": (200, body)})
    out, _ = run([row("D1", "https://a.org/doc.pdf", manifest_body)], web, tmp_path)
    assert not out["telecharges"] and why in out["a_telecharger_a_la_main"][0]["raison"]
    assert not (tmp_path / "files" / "d1.pdf").exists()


def test_the_size_is_checked_when_no_sha256_is_given(tmp_path):
    web = FakeWeb({"https://a.org/robots.txt": (404, b""), "https://a.org/doc.pdf": (200, PDF)})
    out, _ = run([row("D1", "https://a.org/doc.pdf", sha256="", size_kb="900")], web, tmp_path)
    assert "taille" in out["a_telecharger_a_la_main"][0]["raison"]


def test_a_file_already_present_is_skipped_without_any_request(tmp_path):
    (tmp_path / "files").mkdir()
    (tmp_path / "files" / "d1.pdf").write_bytes(PDF)
    web = FakeWeb({})
    out, _ = run([row("D1", "https://a.org/doc.pdf")], web, tmp_path)
    assert out["presents"] == ["D1"] and not web.asked


def test_http_errors_and_bad_file_names_are_reported(tmp_path):
    web = FakeWeb({"https://a.org/robots.txt": (404, b"")})
    out, _ = run([row("D1", "https://a.org/missing.pdf"), {**row("D2", "https://a.org/x.pdf"), "file": "../escape.pdf"}, row("D3", "")], web, tmp_path)
    assert "HTTP 404" in out["a_telecharger_a_la_main"][0]["raison"] and "pas d'URL" in out["a_telecharger_a_la_main"][1]["raison"]
    assert out["refuses"][0]["id"] == "D2" and not (tmp_path.parent / "escape.pdf").exists()


def test_the_manifest_of_the_repository_is_metadata_only():
    rows = fetch.lire_manifeste(REPO / "references" / "manifest.csv")
    assert len(rows) >= 100 and all(r["file"].startswith("files/") and r["url"].startswith("http") for r in rows)
    assert not list((REPO / "references").glob("*.pdf"))
