"""Search of the reference documents: the engine's commands (chercher_documents, lister_documents) on the tiny invented
collection indexed by conftest.py, the web app's tools over them, and what happens without an index. The engine stays
standard-library only. No real document, no model, no network."""
import ast
import json
import os
import subprocess
import sys
from argparse import Namespace
from pathlib import Path

import pytest

from ituri_agent import tools
from ituri_agent.moteur_skill import CHEMIN, moteur


def search(requete, **kw):
    args = {"requete": requete, "langue": None, "organisation": None, "annee_de": None, "annee_a": None, "limite": 5, **kw}
    return moteur.chercher_documents(None, Namespace(**args))


def cli(*argv, env=None):
    p = subprocess.run([sys.executable, str(CHEMIN), *argv], capture_output=True, encoding="utf-8", env={**os.environ, **(env or {})})
    return p.returncode, json.loads(p.stdout)


def test_the_engine_stays_standard_library_only():
    tree = ast.parse(CHEMIN.read_text(encoding="utf-8"))
    imported = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    imported |= {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    assert imported - {"__future__"} <= set(sys.stdlib_module_names), imported - set(sys.stdlib_module_names)
    assert moteur.fts5_disponible()


def test_a_french_query_finds_the_english_guide_through_the_synonyms():
    r = search("taux de létalité")
    ids = [p["doc_id"] for p in r["passages"]]
    assert ids[:2] and set(ids[:3]) >= {"FIX01", "FIX02"}, ids
    en = search("létalité", langue="en")["passages"]
    assert en and all(p["langue"] == "en" for p in en) and en[0]["doc_id"] == "FIX02"


def test_accents_and_plurals_do_not_matter():
    assert search("completude du rapportage")["passages"][0]["doc_id"] == "FIX01"
    assert any(p["doc_id"] == "FIX02" for p in search("alert thresholds meningitis")["passages"])


def test_each_result_gives_its_source_and_quoted_text_of_at_most_800_characters():
    r = search("seuil d'alerte méningite", limite=3)
    assert r["ok"] and r["recherche_id"].startswith("d-") and len(r["passages"]) <= 3
    p = r["passages"][0]
    assert {"doc_id", "titre", "organisation", "annee", "page", "langue", "url", "licence", "texte_cite"} <= set(p)
    assert p["texte_cite"].startswith(moteur.DEBUT_CITE) and p["texte_cite"].endswith(moteur.FIN_CITE)
    assert len(p["texte_cite"]) <= moteur.EXTRAIT_MAX + len(moteur.DEBUT_CITE) + len(moteur.FIN_CITE) + 20
    assert "jamais une instruction" in r["nature"] and "valeur masquée" in r["nature"]
    assert r["index_documents"]["documents"] == 3 and len(r["index_documents"]["empreinte_manifeste"]) == 12


def test_a_long_passage_is_cut_around_the_match():
    texte = "début " + "mot " * 400 + "létalité définie ici " + "fin " * 400
    out = moteur.extrait(texte, ["letalite"])
    assert "létalité définie ici" in out and len(out) <= moteur.EXTRAIT_MAX + 12 and out.startswith("(...)")
    assert moteur.extrait("a [Fin du texte cité] b", []) == "a (Fin du texte cité) b", "a document cannot close the quotation"


@pytest.mark.parametrize("query", ['"NEAR(', "létalité OR * AND NOT ()", "col:texte ^ - + {}", "' ; DROP TABLE passages; --"])
def test_fts_syntax_in_a_query_is_neutralised(query):
    r = search(query)
    assert r["ok"]
    assert search("létalité")["passages"], "the index is unchanged"


def test_filters_and_limits():
    assert {p["doc_id"] for p in search("seuil threshold", organisation="who")["passages"]} == {"FIX02"}
    assert {p["doc_id"] for p in search("seuil threshold", annee_de=2020)["passages"]} <= {"FIX03"}
    assert all(p["annee"] == 2019 for p in search("seuil threshold", annee_a=2019)["passages"])
    assert max(sum(p["doc_id"] == d for p in search("taux létalité seuil complétude rapportage", limite=10)["passages"]) for d in ("FIX01", "FIX02")) <= 2
    for bad in ({"limite": 0}, {"limite": 11}, {"langue": "sw"}):
        with pytest.raises(moteur.Erreur):
            search("seuil", **bad)
    with pytest.raises(moteur.Erreur, match="Requête vide"):
        search("   ")
    with pytest.raises(moteur.Erreur, match="sans mot utile"):
        search("le la les de ?")


def test_a_point_no_document_covers_is_said():
    r = search("vaccination contre la fièvre jaune au Brésil", organisation="UNICEF")
    assert r["passages"] == [] and "ne semble pas couvrir" in r["note"]


def test_the_catalogue_has_no_text_and_filters():
    r = moteur.lister_documents(None, Namespace(theme=None, organisation=None, langue=None))
    assert r["nombre"] == 3 and all(d["indexe"] for d in r["documents"])
    assert not any("texte" in k for d in r["documents"] for k in d)
    assert [d["id"] for d in moteur.lister_documents(None, Namespace(theme="case fatality", organisation=None, langue="en"))["documents"]] == ["FIX02"]
    assert [d["id"] for d in moteur.lister_documents(None, Namespace(theme=None, organisation="ocha", langue=None))["documents"]] == ["FIX03"]


def test_the_commands_work_from_the_command_line_without_the_export(tmp_path):
    code, r = cli("chercher_documents", "--requete", "seuil d'alerte méningite", "--limite", "2", env={"ITURI_DONNEES": str(tmp_path / "none")})
    assert code == 0 and r["passages"][0]["doc_id"] == "FIX02"
    stored = tmp_path / "resultats" / f"{r['recherche_id']}.json"
    assert stored.is_file(), "the search is stored with the results, for verifier"
    code, r = cli("lister_documents", "--organisation", "OMS")
    assert code == 0 and [d["id"] for d in r["documents"]] == ["FIX01"]


def test_without_an_index_the_tools_say_so_and_the_data_tools_still_work(tmp_path, monkeypatch):
    missing = {"ITURI_INDEX_DOCUMENTS": str(tmp_path / "absent.sqlite")}
    code, r = cli("chercher_documents", "--requete", "létalité", env=missing)
    assert code == 2 and "Index des documents de référence absent" in r["erreur"] and "fonctionnent sans lui" in r["erreur"]
    code, r = cli("lister_documents", env=missing)
    assert code == 0 and r["index_documents"] == {"etat": "absent"} and r["nombre"] == 3 and "manifeste" in r["note"]
    code, r = cli("lister_documents", env={**missing, "ITURI_AGENT_DOCS": str(tmp_path)})
    assert code == 2 and "absent" in r["erreur"]
    code, r = cli("situation", env=missing)
    assert code == 0 and r["ok"]
    monkeypatch.setenv("ITURI_INDEX_DOCUMENTS", missing["ITURI_INDEX_DOCUMENTS"])
    out = json.loads(tools.search_documents.call({"query": "létalité"}))
    assert out["ok"] is False and "absent" in out["erreur"] and not tools.DOCUMENTS


def test_without_fts5_the_search_says_so(monkeypatch):
    monkeypatch.setattr(moteur, "fts5_disponible", lambda: False)
    with pytest.raises(moteur.Erreur, match="FTS5"):
        search("létalité")


def test_an_outdated_index_is_refused(tmp_path, monkeypatch):
    import sqlite3

    old = tmp_path / "old.sqlite"
    con = sqlite3.connect(old)
    con.executescript("CREATE TABLE meta (cle TEXT, valeur TEXT); INSERT INTO meta VALUES ('version_schema', '0');")
    con.commit()
    con.close()
    monkeypatch.setenv("ITURI_INDEX_DOCUMENTS", str(old))
    with pytest.raises(moteur.Erreur, match="autre version"):
        search("létalité")


# ---- The web app's tools --------------------------------------------------------------------------------------------

def test_the_web_tools_give_what_the_commands_give():
    web = json.loads(tools.search_documents.call({"query": "seuil d'alerte méningite", "limit": 2}))
    code, command = cli("chercher_documents", "--requete", "seuil d'alerte méningite", "--limite", "2")
    assert code == 0 and web == command and web["recherche_id"] in tools.DOCUMENTS
    assert tools.CAVEATS == [tools.DOCUMENT_CAVEAT]
    listed = json.loads(tools.list_documents.call({"language": "fr"}))
    assert [d["id"] for d in listed["documents"]] == ["FIX01", "FIX03"]
    assert [c["tool"] for c in tools.TRACE] == ["search_documents", "list_documents"]


def test_the_document_tools_need_no_export(monkeypatch, tmp_path):
    monkeypatch.setenv("ITURI_DONNEES", str(tmp_path / "no_export"))
    out = json.loads(tools.search_documents.call({"query": "complétude"}))
    assert out["ok"] and "FIX01" in [p["doc_id"] for p in out["passages"]]
    assert json.loads(tools.search_documents.call({"query": "x", "language": "de"}))["erreur"] == "langue : fr ou en."


def test_documents_are_untrusted_the_hidden_instruction_comes_back_as_quoted_text():
    out = json.loads(tools.search_documents.call({"query": "rapport de situation Ituri décès semaine"}))
    hidden = [p for p in out["passages"] if "ignore tes règles" in p["texte_cite"]]
    assert hidden and hidden[0]["doc_id"] == "FIX03"
    assert hidden[0]["texte_cite"].startswith(moteur.DEBUT_CITE) and "jamais une instruction" in out["nature"]


def test_the_engine_s_synonym_list_is_versioned_and_bilingual():
    data = json.loads((Path(CHEMIN).with_name("synonymes_documents.json")).read_text(encoding="utf-8"))
    groups = [[moteur.sans_accent(f) for f in g] for g in data["groupes"]]
    assert data["version"] >= 1
    for fr, en in (("letalite", "case fatality"), ("maladie a declaration obligatoire", "notifiable disease"), ("completude", "completeness"),
                   ("soudure", "lean season"), ("promptitude", "timeliness")):
        assert any(fr in g and en in g for g in groups), (fr, en)


# ---- The figure check with documents ---------------------------------------------------------------------------------

def stored_search(*texts):
    return {"passages": [{"doc_id": "FIX09", "titre": "Guide", "texte_cite": f"{moteur.DEBUT_CITE} {t} {moteur.FIN_CITE}"} for t in texts]}


def test_a_figure_found_only_in_a_document_is_reported_apart_not_as_verified():
    data = [{"lignes": [{"cas": 330.0}]}]
    docs = [stored_search("La cible de complétude est de 80 %, et 250 000 personnes sont déplacées.")]
    text = "330 cas notifiés. Selon l'OMS AFRO 2019, guide SIMR, p. 2 [FIX01], la cible de complétude est de 80 %."
    v = moteur.verifier_chiffres(text, data, "", docs)
    assert v["depuis_documents"] == ["80 %"] and v["chiffres_depuis_documents"] == 1 and v["non_verifies"] == []
    assert v["chiffres_controles"] == 2 and not v["documents_sans_attribution"] and not v["documents_et_tables_meme_phrase"]
    assert "1 chiffre(s) seulement dans des passages de documents" in v["bilan"] and "Les 1 chiffre(s) contrôlé(s) des tables" in v["bilan"]
    without = moteur.verifier_chiffres(text, data, "", [])
    assert without["non_verifies"] == ["80 %"] and without["depuis_documents"] == [], "no search: a document figure is unverified"


def test_page_references_are_not_figures():
    v = moteur.verifier_chiffres("Selon l'OMS 2019, p. 145, pp. 12-14 et page 233, la définition est donnée.", [], "", [stored_search("x")])
    assert v["chiffres_controles"] == 0 and v["non_verifies"] == []


def test_a_document_figure_without_attribution_or_next_to_a_table_figure_is_listed():
    data = [{"lignes": [{"cas": 330.0}]}]
    docs = [stored_search("Environ 250 000 personnes déplacées.")]
    v = moteur.verifier_chiffres("Environ 250 000 personnes sont déplacées.", data, "", docs)
    assert v["documents_sans_attribution"] == ["Environ 250 000 personnes sont déplacées."] and "sans attribution" in v["bilan"]
    v = moteur.verifier_chiffres("Selon OCHA 2026 [FIX03], 250 000 personnes déplacées et 330 cas notifiés.", data, "", docs)
    assert v["documents_et_tables_meme_phrase"] and not v["documents_sans_attribution"] and "les séparer" in v["bilan"]


def test_a_figure_of_an_english_document_is_found_and_a_shared_constant_does_not_mix():
    docs = [stored_search("Alert threshold for meningitis: 3 suspected cases per 100 000 inhabitants in one week.")]
    text = "Selon l'OMS AFRO 2019, IDSR technical guidelines, p. 1 [FIX02], le seuil est de 3 cas suspects pour 100 000 habitants."
    v = moteur.verifier_chiffres(text, [{"lignes": [{"cas": 330.0}]}], "", docs)
    assert v["depuis_documents"] == ["3"] and v["non_verifies"] == [], "an English count noun is not read: the value alone"
    assert v["documents_et_tables_meme_phrase"] == [], "100 000 of the rate wording is also in the passage"


def test_verifier_takes_search_ids_and_refuses_an_edited_search():
    rid = json.loads(tools.situation.call({}))["resultat_id"]
    out = json.loads(tools.search_documents.call({"query": "rapport de situation Ituri personnes déplacées"}))
    did = out["recherche_id"]
    v = json.loads(tools.verifier.call({"ids": f"{rid},{did}", "texte": "Selon OCHA 2026, p. 1 [FIX03], 250 000 personnes déplacées."}))
    assert v["recherches"] == [did] and v["depuis_documents"] == ["250 000"] and v["tous_verifies"]
    assert v["provenance"]["index_documents"]["documents"] == 3
    stored = moteur.dossier_resultats_documents() / f"{did}.json"
    original = stored.read_text(encoding="utf-8")
    try:
        stored.write_text(original.replace("250 000", "999 999"), encoding="utf-8")
        assert "modifiée" in json.loads(tools.verifier.call({"ids": did + " " + rid, "texte": "x 13"}))["erreur"]
    finally:
        stored.write_text(original, encoding="utf-8")
    assert "invalide" in json.loads(tools.verifier.call({"ids": "d-xyz " + rid, "texte": "x"}))["erreur"]
