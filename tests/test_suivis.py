"""The follow-up questions built by the server from the tool calls of an answer (ituri_agent/suivis.py): deterministic,
answerable by the tools, on cases and reporting only, never on masked deaths, causes, forecasts or recommendations."""
import re

from ituri_agent import suivis, tools
from ituri_agent.agent import followups

MALADIES = {"IRA": "Infections respiratoires aiguës", "PALUDISME SUSP": "Paludisme suspect",
            "PALUDISME CONF": "Paludisme confirmé", "ROUGEOLE": "Rougeole"}
FORBIDDEN = re.compile(r"\b(décès|deces|pourquoi|cause|prévoir|prévision|recommand|faudrait|devrait|masqu)", re.I)


def result(tool, filters, rows=(), rid="r-1"):
    return {"id": rid, "tool": tool, "filters": filters, "rows": list(rows)}


def test_after_a_ranking_the_series_of_the_top_zone_the_other_measure_and_the_province():
    r = result("classement", {"maladie": "IRA", "de": 17, "a": 20, "mesure": "cas", "top": 5},
               [{"zone": "Echo", "code_zone": "ECHO", "cas": 900}, {"zone": "Bravo", "code_zone": "BRAVO", "cas": 700}])
    assert suivis.proposer([r], [], MALADIES, 20) == [
        "Comment ont évolué les cas d'infections respiratoires aiguës (IRA) dans la zone de santé Echo de S17 à S20 ?",
        "Quelles zones de santé ont le plus fort taux de cas d'infections respiratoires aiguës (IRA) pour 100 000 habitants de S17 à S20 ?",
        "Comment ont évolué les cas d'infections respiratoires aiguës (IRA) dans la province de S17 à S20 ?",
    ]


def test_after_a_province_series_the_ranking_of_the_zones_and_their_reporting():
    r = result("serie", {"maladie": "ROUGEOLE", "zones": "province", "de": 1, "a": 20})
    assert suivis.proposer([r], [], MALADIES, 20) == [
        "Quelles zones de santé ont notifié le plus de cas de rougeole (ROUGEOLE) de S1 à S20 ?",
        "Quel a été le rapportage des zones de santé en S20 ?",
    ]


def test_after_a_zone_series_the_province_the_ranking_and_the_reporting_of_the_zone():
    r = result("serie", {"maladie": "IRA", "zones": ["ALPHA", "BRAVO"], "de": 5, "a": 5},
               [{"territoire": "Alpha", "code_zone": "ALPHA", "cas": 10}])
    out = suivis.proposer([r], [], MALADIES, 20)
    assert out == ["Comment ont évolué les cas d'infections respiratoires aiguës (IRA) dans la province en S5 ?",
                   "Quelles zones de santé ont notifié le plus de cas d'infections respiratoires aiguës (IRA) en S5 ?",
                   "Quel a été le rapportage de la zone de santé Alpha en S5 ?"]


def test_after_the_situation_of_a_week_the_disease_with_the_most_cases():
    rows = [{"maladie": "Rougeole", "code": "ROUGEOLE", "cas_semaine": 40.0}, {"maladie": "IRA", "code": "IRA", "cas_semaine": 800.0},
            {"maladie": "Paludisme suspect", "code": "PALUDISME SUSP", "cas_semaine": None}]
    out = suivis.proposer([result("situation", {"semaine": 12}, rows)], [], MALADIES, 20)
    assert out[0] == "Quelles zones de santé ont notifié le plus de cas d'infections respiratoires aiguës (IRA) en S12 ?"
    assert out[1].endswith("dans la province de S1 à S12 ?") and out[2] == "Quel a été le rapportage des zones de santé en S12 ?"


def test_after_the_reporting_the_situation_and_confirmed_malaria_in_the_least_complete_zone():
    rows = [{"zone": "Golf", "code_zone": "GOLF", "couverture_4_semaines": 0.5}, {"zone": "Alpha", "code_zone": "ALPHA", "couverture_4_semaines": 1}]
    out = suivis.proposer([result("qualite", {"semaine": 20, "zone": "toutes"}, rows)], [], MALADIES, 20)
    assert out == ["Quelle est la situation épidémiologique de S20 : maladies, alertes et zones absentes ?",
                   "Comment ont évolué les cas de paludisme confirmé (PALUDISME CONF) dans la zone de santé Golf de S17 à S20 ?"]


def test_what_the_answer_already_has_is_not_suggested_and_the_published_result_comes_first():
    ranking = result("classement", {"maladie": "IRA", "de": 1, "a": 20, "mesure": "cas", "top": 3},
                     [{"zone": "Echo", "code_zone": "ECHO"}], rid="r-a")
    province = result("serie", {"maladie": "IRA", "zones": "province", "de": 1, "a": 20}, rid="r-b")
    out = suivis.proposer([ranking, province], [], MALADIES, 20, publie="r-a")
    assert out[0].startswith("Comment ont évolué les cas d'infections respiratoires aiguës (IRA) dans la zone de santé Echo")
    assert not any("dans la province de S1 à S20" in q or "ont notifié le plus de cas" in q for q in out)
    assert len(out) == len(set(out)) <= suivis.MAX


def test_after_a_document_search_a_data_question_on_the_disease_it_names():
    calls = [{"tool": "search_documents", "args": {"query": "définition de cas de la rougeole"}}]
    assert suivis.proposer([], calls, MALADIES, 20) == ["Comment ont évolué les cas de rougeole (ROUGEOLE) dans la province de S1 à S20 ?"]
    calls = [{"tool": "search_documents", "args": {"query": "complétude du rapportage"}}]
    assert suivis.proposer([], calls, MALADIES, 20) == ["Quel a été le rapportage des zones de santé en S20 ?"]
    # "paludisme" alone names two diseases: no disease is chosen, the situation of the last week instead.
    calls = [{"tool": "search_documents", "args": {"query": "paludisme seuil"}}]
    assert suivis.proposer([], calls, MALADIES, 20) == ["Quelle est la situation épidémiologique de la dernière semaine : maladies, alertes et zones absentes ?"]


def test_nothing_to_build_on_gives_no_suggestion():
    assert suivis.proposer([], [], MALADIES, 20) == []
    assert suivis.proposer([], [{"tool": "search_documents", "args": {"query": "rougeole"}}], {}, None) == []
    assert suivis.proposer([result("classement", {})], [], MALADIES, 20) == []  # a result without its filters


def test_no_suggestion_asks_for_deaths_causes_forecasts_or_advice():
    rows = [{"zone": "Echo", "code_zone": "ECHO", "territoire": "Echo", "cas_semaine": 3.0, "code": "IRA"}]
    every = []
    for tool, f in [("classement", {"maladie": "ROUGEOLE", "de": 1, "a": 20, "mesure": "taux"}), ("serie", {"maladie": "IRA", "zones": "province", "de": 1, "a": 20}),
                    ("serie", {"maladie": "IRA", "zones": ["ECHO"], "de": 1, "a": 20}), ("situation", {"semaine": 20}),
                    ("qualite", {"semaine": 20, "zone": "ECHO"})]:
        every += suivis.proposer([result(tool, f, rows)], [], MALADIES, 20)
    assert len(every) >= 10 and not [q for q in every if FORBIDDEN.search(q)]
    assert all(q.endswith(" ?") for q in every)


def test_on_the_invented_export_from_the_engine_results():
    tools.classement.call({"maladie": "IRA", "de": 17, "a": 20, "top": 3})
    out = followups()
    top = next(iter(tools.RESULTS.values()))["rows"][0]["zone"]
    assert 2 <= len(out) <= 3 and out[0] == (f"Comment ont évolué les cas d'infections respiratoires aiguës (IRA) dans la zone de santé {top} de S17 à S20 ?")
