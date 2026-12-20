"""The browser client in a real browser (Chrome, or Playwright's Chromium), under the production Content-Security-Policy,
with scripted model replies over the invented export. Ported from wfp-chad-data-assistant. Skipped when Playwright or
a browser is not available."""
import json
import re
import socket
import tempfile
import threading
import time
from argparse import Namespace
from pathlib import Path

import app as webapp
import pytest
import uvicorn
from scripted_model import ScriptedClient
from webutil import PASSWORD, add, publish

from ituri_agent import tools
from ituri_agent.agent import IturiAgent
from ituri_agent.moteur_skill import moteur

sync_api = pytest.importorskip("playwright.sync_api")


CASES = {
    "classement": ([[("classement", {"maladie": "IRA", "top": 5})], publish(chart="bar", x="zone", y="cas", note="Cas notifiés.")],
                   "**Echo en tête.** Voir `classement`.\n\n- Premier point\n- Second point\n\n| Zone | Rang |\n| --- | --- |\n| Echo | 1 |"),
    "courbe": ([[("serie", {"maladie": "IRA", "zones": "ALPHA,BRAVO"})], publish(chart="line", x="semaine", y="cas", series="territoire")], "Courbes."),
    "chaleur": ([[("serie", {"maladie": "IRA", "zones": "ALPHA,BRAVO,CHARLIE"})], publish(chart="heatmap", x="semaine", y="territoire", series="cas")], "Chaleur."),
    "deces": ([[("serie", {"maladie": "FHA", "zones": "ALPHA,BRAVO"})], publish(chart="line", x="semaine", y="deces", series="territoire")], "Décès."),
    "invente": ([[("situation", {})]], "98 765 cas en tout."),
    # Two tables, none published, and an answer that drops the cautions: the server still shows them.
    "avertissements": ([[("serie", {"maladie": "FHA"})], [("classement", {"maladie": "FHA"})]], "Voilà."),
    # Tools with cautions, then no text at all: the table and the cautions still show.
    "muet": ([[("classement", {"maladie": "FHA", "top": 3})]], ""),
    "peu": ([[("catalogue", {})]], "Il y a 8 zones."),
    # A stated change whose direction word contradicts its two figures (written from the engine's own series).
    "sens": ([[("serie", {"maladie": "IRA", "de": 1, "a": 2})]], None),
    "attaque": ([], "<img src=x onerror=\"window.INJECTED=1\"> <script>window.INJECTED=1</script> **simple**"),
    # A search of the reference documents, cited with its page: the list of cited documents and the figure kept apart.
    "guide": ([[("search_documents", {"query": "complétude du rapportage"})]],
              "Selon l'OMS AFRO 2019, guide technique SIMR, p. 2 [FIX01], la cible de complétude du rapportage est de 80 %."),
}


# The questions as the model received them, place line included.
ASKED = []


class Router(IturiAgent):
    def __init__(self):
        super().__init__(client=ScriptedClient([]))

    def ask(self, question, on_event=None):
        ASKED.append(question)
        # A follow-up question names no case: it gets the plain one.
        key = next((k for k in CASES if k in question), "peu")
        self.client.script, self.client.answer = CASES[key]
        if key == "sens":
            self.client.answer = contradicted()
        return super().ask(question, on_event)


def contradicted():
    """A sentence whose direction word contradicts the first two weeks of the province's IRA series."""
    s1, s2 = (int(r["cas"]) for r in moteur.serie(tools.ouvrir(), Namespace(maladie="IRA", zone=None, de=1, a=2))["lignes"])
    word = "baisse" if s2 > s1 else "hausse"
    return f"Les cas sont en {word} : ils sont passés de {s1} à {s2} cas."


def serve(must_change=False):
    """A server with its own accounts in a temporary folder, and one account (ana@example.org)."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    state = Path(tempfile.mkdtemp(prefix="ituri_browser_"))
    acc = add(webapp.open_accounts(state), must_change=must_change)
    server = uvicorn.Server(uvicorn.Config(webapp.create_app(acc, Router, state), host="127.0.0.1", port=port, log_level="error"))
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(100):
        if server.started:
            return server, f"http://127.0.0.1:{port}"
        time.sleep(0.05)
    raise RuntimeError("server did not start")


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        b = None
        for kw in ({"channel": "chrome"}, {}):
            try:
                b = p.chromium.launch(headless=True, **kw)
                break
            except Exception:  # no Chrome, or no Chromium downloaded by Playwright
                continue
        if b is None:
            pytest.skip("No Chrome or Chromium available for Playwright.")
        yield b
        b.close()


@pytest.fixture
def page(browser):
    server, url = serve()
    context = browser.new_context(accept_downloads=True, viewport={"width": 1280, "height": 900})
    p = context.new_page()
    p.problems, p.outside = [], []
    p.on("pageerror", lambda e: p.problems.append(str(e)))
    p.on("console", lambda m: p.problems.append(m.text) if m.type == "error" else None)
    p.on("request", lambda r: p.outside.append(r.url) if not r.url.startswith((url, "data:", "blob:")) else None)
    p.goto(url)
    sign_in(p)
    yield p
    context.close()
    server.should_exit = True


def sign_in(p, password=PASSWORD):
    p.wait_for_selector("#lock:not([hidden])")
    p.fill("#email", "ana@example.org")
    p.fill("#password", password)
    p.click("#lock button[type=submit]")


def ask(p, question):
    turns = p.locator(".turn .a").count()
    p.fill("#question", question)
    p.press("#question", "Enter")
    # Not wait_for_function: it polls with eval, which the app's Content-Security-Policy rightly blocks.
    p.locator(".turn .a").nth(turns).wait_for(timeout=15000)
    return p.locator(".turn").last


def test_home_page_shows_the_logo_the_caution_and_the_starters(page):
    page.wait_for_selector("#app:not([hidden])")
    assert page.locator(".example").count() == 4
    assert "Ana Test" in page.locator("#who").text_content()
    assert page.locator("#welcome").is_visible() and "DONNÉES SYNTHÉTIQUES" in page.locator("#banner").text_content()
    assert "8 zones de santé" in page.locator("#kicker").text_content()
    assert "pas l'incidence réelle" in page.locator(".caution").text_content()
    logo = page.locator(".brand .logo")
    assert logo.is_visible() and logo.evaluate("i => i.naturalWidth > 0") and round(logo.bounding_box()["width"]) == 32
    assert page.locator("link[rel=icon]").get_attribute("href") == "/static/logo.svg"
    assert not page.problems and not page.outside


@pytest.mark.parametrize(("question", "rows"), [("classement", 5), ("courbe", 40), ("chaleur", 60)])
def test_every_chart_type_draws(page, question, rows):
    turn = ask(page, question)
    turn.locator(".chart svg").first.wait_for(timeout=10000)
    assert turn.locator("table.data tbody tr").count() == rows
    assert not page.problems and not page.outside


def test_a_chart_of_masked_deaths_is_refused_and_the_table_shows_instead(page):
    turn = ask(page, "deces")
    assert turn.locator(".chart").count() == 0 and turn.locator(".result table").count() == 1
    assert "Décès masqués" in turn.locator(".cautions").text_content()


def test_answer_text_is_rendered_safely(page):
    turn = ask(page, "attaque")
    assert turn.locator(".answer-text img, .answer-text script").count() == 0
    assert "<img" in turn.locator(".answer-text").text_content()
    assert turn.locator(".answer-text strong").text_content() == "simple"
    assert page.evaluate("window.INJECTED") is None
    assert turn.locator(".cautions").count() == 0


def test_table_filter_sort_and_csv(page):
    turn = ask(page, "classement")
    assert turn.locator(".answer-text table.md").count() == 1 and turn.locator(".answer-text code").text_content() == "classement"
    total = turn.locator("table.data tbody tr").count()
    turn.locator(".table-bar input").fill("Echo")
    assert turn.locator("table.data tbody tr").count() == 1 < total
    with page.expect_download() as d:
        turn.locator(".table-bar .small").click()
    assert d.value.suggested_filename.startswith("Ituri_r-") and d.value.suggested_filename.endswith(".csv")
    text = Path(d.value.path()).read_text(encoding="utf-8-sig")
    assert text.count("\n") == 1 and "Echo" in text
    assert "Source." in turn.locator(".result .provenance").text_content() and "dededededede" in turn.locator(".result .provenance").text_content()


def test_sources_list_the_tool_calls(page):
    turn = ask(page, "classement")
    turn.locator(".sources summary").click()
    assert "classement" in turn.locator(".sources").text_content()
    assert page.locator("#tool-count").text_content() == "2"


def test_the_check_of_the_figures_and_the_trace(page):
    turn = ask(page, "invente")
    warn = turn.locator(".grounding.warn")
    assert warn.count() == 1 and "Non trouvés dans les résultats des outils, à vérifier avant usage : 98 765." in warn.text_content()
    with page.expect_download() as d:
        turn.locator("button.trace").click()
    trace = json.loads(Path(d.value.path()).read_text(encoding="utf-8-sig"))
    assert trace["verification"]["non_verifies"] == ["98 765"] and trace["tool_calls"][0]["tool"] == "situation"
    assert json.loads(trace["tool_outputs"][0])["outil"] == "situation" and trace["provenance"]["modele"]
    assert not page.problems and not page.outside


def test_the_check_shows_a_direction_that_contradicts_the_figures(page):
    turn = ask(page, "sens")
    text = turn.locator(".grounding.warn").text_content()
    sentence = contradicted()
    assert "Sens contredit par les chiffres : la réponse dit" in text and sentence in text
    assert not page.problems and not page.outside


def test_the_cautions_of_the_tools_show_under_an_unpublished_answer(page):
    turn = ask(page, "avertissements")
    assert turn.locator(".result").count() == 0 and turn.locator(".answer-text").text_content() == "Voilà."
    box = turn.locator(".cautions")
    assert box.count() == 1 and box.is_visible()
    text = box.text_content()
    assert "DONNÉES SYNTHÉTIQUES" in text and "Décès masqués" in text
    assert box.locator("li").count() == len(set(t.strip() for t in box.locator("li").all_text_contents()))


def test_an_answer_with_no_text_still_shows_its_table_and_cautions(page):
    turn = ask(page, "muet")
    assert turn.locator(".error").count() == 0
    assert turn.locator(".answer-text").text_content() == "Pas de réponse écrite du modèle."
    assert turn.locator(".result table").count() == 1 and "fourchette" in turn.locator(".cautions").text_content()
    assert not page.problems and not page.outside


def test_the_check_says_how_many_figures_were_not_checked(page):
    turn = ask(page, "peu")
    assert turn.locator(".grounding.ok").text_content() == "Aucun chiffre à contrôler dans cette réponse. 1 non contrôlé(s) (entiers de 0 à 12 sans unité, années)."


def test_the_answer_shows_where_it_comes_from(page):
    turn = ask(page, "courbe")
    answer = turn.locator(".a > .provenance").text_content()
    assert answer.startswith("Provenance.") and "Données synthétiques" in answer and "Assistant : version" in answer
    assert "révision 1" in answer and "Modèle : claude-opus-5-5" in answer and "Période : S1 à S20" in answer


def test_the_welcome_page_opens_the_example(page):
    page.locator(".welcome-links [data-open=example]").click()
    turn = page.locator(".turn").last
    turn.locator(".chart svg").first.wait_for(timeout=10000)
    assert turn.locator(".example-tag").count() == 1 and turn.locator(".grounding.ok").count() == 1
    assert page.locator(".history li").count() == 1 and page.locator("#tool-count").text_content() == "2"
    assert not page.problems and not page.outside


def test_how_it_works_and_zones_pages(page):
    page.locator(".side-nav [data-open=how]").click()
    page.locator("#info-body h2").wait_for()
    assert page.locator("#info-body h2").text_content() == "Comment ça marche" and page.locator("#welcome").is_hidden()
    assert page.locator("#info-body [data-fill=max_tool_rounds]").text_content() == str(tools.LIMITS["max_tool_rounds"])
    page.locator(".side-nav [data-open=zones]").click()
    page.locator("#info-body table").first.wait_for()
    body = page.locator("#info-body").text_content()
    assert page.locator("#info-body h2").text_content() == "Zones et données"
    assert page.locator("#info-body table").first.locator("tbody tr").count() == 8 and "publish_result" in body
    assert "Ce qui est masqué" in body and "moins de 5" in body and "Assistant version" in body
    page.click("#info-back")
    assert page.locator("#info").is_hidden() and page.locator("#welcome").is_visible()
    assert not page.problems and not page.outside


def test_feedback_on_an_answer(page):
    turn = ask(page, "classement")
    turn.locator(".feedback .rate").nth(1).click()
    turn.locator(".feedback textarea").fill("Il manque le taux.")
    turn.locator(".feedback .small").click()
    page.locator(".feedback .muted").wait_for()
    assert "enregistré" in turn.locator(".feedback").text_content()
    assert re.match(r"Questions aujourd'hui : [1-9]\d* sur \d+", page.locator("#usage").text_content())


def test_history_survives_a_reload(page):
    ask(page, "classement")
    page.wait_for_selector(".history li")  # the list is reloaded just after the answer shows
    assert page.locator(".history li").count() == 1
    page.reload()
    page.wait_for_selector(".history li")
    page.locator(".history li button").first.click()
    page.locator(".turn").first.wait_for()
    assert page.locator(".turn").count() == 1


def test_new_chat_starts_empty(page):
    ask(page, "classement")
    page.click("#new-chat")
    assert page.locator(".turn").count() == 0 and page.locator("#welcome").is_visible()


def test_no_horizontal_scroll_on_a_phone(page):
    page.set_viewport_size({"width": 390, "height": 800})
    ask(page, "courbe")
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")


def test_sign_in_a_temporary_password_and_sign_out(browser):
    server, url = serve(must_change=True)
    context = browser.new_context()
    p = context.new_page()
    p.goto(url)
    assert p.locator("#lock .lock-logo").is_visible()
    sign_in(p, password="wrong-password")
    p.locator("#lock-error:not(:empty)").wait_for()
    assert not p.locator("#app").is_visible() and "incorrect" in p.locator("#lock-error").text_content()
    sign_in(p)
    p.wait_for_selector("#change:not([hidden])")
    assert p.locator("#change-cancel").is_hidden() and not p.locator("#app").is_visible()
    p.fill("#pw-current", PASSWORD)
    p.fill("#pw-new", "A-much-better-pass-7")
    p.fill("#pw-again", "A-different-pass-8")
    p.click("#change button[type=submit]")
    assert "diffèrent" in p.locator("#change-error").text_content()
    p.fill("#pw-again", "A-much-better-pass-7")
    p.click("#change button[type=submit]")
    p.wait_for_selector("#app:not([hidden])")
    p.click("#sign-out")
    p.wait_for_selector("#lock:not([hidden])")
    assert p.locator(".turn").count() == 0
    context.close()
    server.should_exit = True


def test_chats_come_back_after_signing_in_again(page):
    ask(page, "classement")
    page.click("#sign-out")
    sign_in(page)
    page.wait_for_selector(".history li")
    page.locator(".history li button").first.click()
    page.locator(".turn").first.wait_for()
    assert page.locator(".turn").count() == 1 and not page.problems


def test_the_cited_documents_are_listed_with_their_link_and_their_figures_kept_apart(page):
    turn = ask(page, "guide")
    box = turn.locator(".documents")
    assert box.count() == 1 and box.locator(".documents-title").text_content() == "Documents cités"
    item = box.locator("li")
    assert item.count() == 1 and "OMS Bureau régional de l'Afrique, 2019, p. 2 [FIX01]" in item.text_content()
    link = item.locator("a")
    assert link.get_attribute("href") == "https://example.org/simr-guide.pdf" and link.get_attribute("rel") == "noopener noreferrer"
    check = turn.locator(".grounding.ok").text_content()
    assert "Chiffres tirés des documents cités, pas des tables" in check and "80 %" in check
    assert "Documents : index du" in turn.locator(".a > .provenance").text_content()
    assert not page.problems and not page.outside


def report_of(page, turn):
    with page.expect_download() as d:
        turn.locator("button.report").click()
    return d.value.suggested_filename, Path(d.value.path()).read_text(encoding="utf-8-sig")


def test_the_report_of_an_answer_is_one_offline_html_file_without_script(page, browser):
    turn = ask(page, "classement")
    turn.locator(".chart svg").first.wait_for(timeout=10000)
    name, html = report_of(page, turn)
    assert re.fullmatch(r"ituri-reponse-\d{4}-\d{2}-\d{2}-1\.html", name)
    assert html.startswith("<!doctype html>") and "<script" not in html.lower()
    assert """<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:">""" in html
    assert "DONNÉES SYNTHÉTIQUES" in html and "<strong>Echo en tête.</strong>" in html and "<svg" in html
    for part in ("Question", "Réponse", "À lire avec prudence", "Contrôle des chiffres", "Provenance", "Appels d'outils", "publish_result", "dededededede"):
        assert part in html, part
    # Opened on its own, it shows the whole table and the chart, and asks for nothing outside the file.
    shown = browser.new_context().new_page()
    outside = []
    shown.on("request", lambda r: outside.append(r.url) if not r.url.startswith(("data:", "about:")) else None)
    shown.set_content(html)
    assert shown.locator("table.data tbody tr").count() == 5 and shown.locator(".chart svg").count() == 1
    assert shown.locator(".cautions li").count() >= 1 and shown.locator("details.sources[open]").count() == 1
    assert not outside and not page.problems and not page.outside
    shown.context.close()


def test_the_report_escapes_the_answer_text(page, browser):
    turn = ask(page, "attaque")
    _, html = report_of(page, turn)
    assert "<img" not in html and "<script" not in html.lower() and "&lt;img src=x" in html and "&lt;script&gt;" in html
    shown = browser.new_context().new_page()
    shown.set_content(html)
    assert shown.locator("img, script").count() == 0 and shown.evaluate("window.INJECTED") is None
    assert shown.locator(".answer-text strong").text_content() == "simple" and "DONNÉES SYNTHÉTIQUES" in shown.locator(".banner").text_content()
    shown.context.close()


def test_follow_up_questions_are_buttons_that_ask_them(page):
    turn = ask(page, "classement")
    buttons = turn.locator(".followups button")
    assert 2 <= buttons.count() <= 3
    first = buttons.first.text_content()
    assert first.startswith("Comment ont évolué les cas d'infections respiratoires aiguës (IRA) dans la zone de santé")
    buttons.first.click()
    page.locator(".turn .a").nth(1).wait_for(timeout=15000)
    assert page.locator(".turn .q").nth(1).text_content() == first and ASKED[-1] == first
    assert page.locator(".turn").count() == 2 and not page.problems


def test_at_opens_the_places_and_the_place_picked_goes_with_the_question(page):
    page.wait_for_selector("#app:not([hidden])")
    box, listbox = page.locator("#question"), page.locator("#places")
    box.click()
    box.press_sequentially("classement @ÉC")  # accents and case ignored
    listbox.wait_for()
    assert listbox.locator("li").count() == 1 and listbox.locator("li").first.text_content().startswith("Echo")
    box.press("Escape")
    assert listbox.is_hidden()
    box.press("Backspace")
    listbox.wait_for()
    assert listbox.locator("li").count() >= 2  # "@É": every zone whose name or code holds an e
    box.press("ArrowDown")
    box.press("ArrowUp")
    first = listbox.locator("li").first.locator("span").first.text_content()
    box.press("Tab")
    assert listbox.is_hidden() and box.input_value() == f"classement {first} "
    chip = page.locator("#place-chip")
    assert chip.is_visible() and f"Lieu : {first} (zone de santé)" in chip.text_content()
    chip.locator("button").click()
    assert chip.is_hidden()
    box.fill("")
    box.press_sequentially("classement @ech")
    listbox.wait_for()
    box.press("Enter")
    assert box.input_value() == "classement Echo " and chip.is_visible()
    box.press("Enter")
    page.locator(".turn .a").first.wait_for(timeout=15000)
    assert ASKED[-1] == "[Lieu choisi : Echo (zone de santé)]\nclassement Echo"
    turn = page.locator(".turn").last
    assert turn.locator(".q").text_content() == "classement Echo" and turn.locator(".place-tag").text_content() == "Lieu choisi : Echo (zone de santé)"
    assert chip.is_hidden() and not page.problems and not page.outside
