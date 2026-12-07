"""The README screenshots, on the invented export (zones Alpha to Hotel) with scripted replies: real figures must never
appear here. No API key, no agreement file, no real data.

    python docs/make_screenshots.py

Needs the packages of requirements-dev.txt (Playwright) and Chrome, Edge or Playwright's Chromium.
"""
import os
import shutil
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
for p in (REPO, REPO / "web", REPO / "tests", REPO / "demo"):
    sys.path.insert(0, str(p))
# A throwaway folder for the accounts, the invented export and the outputs: nothing here touches this computer's
# accounts or data. No key and no agreement file: every reply is scripted and real data stay refused.
ROOT = Path(tempfile.mkdtemp(prefix="ituri_screens_"))
for key in ("ANTHROPIC_API_KEY", "ITURI_AGENT_PROVIDER", "ITURI_AGENT_MODEL", "ITURI_AGENT_BASE_URL", "ITURI_AGENT_API_KEY_ENV"):
    os.environ.pop(key, None)
os.environ["ITURI_AGENT_STATE"] = str(ROOT / "state")
os.environ["ITURI_ACCORD"] = str(ROOT / "sans_accord.json")
os.environ["ITURI_SORTIES"] = str(ROOT / "sorties")
os.environ.pop("ITURI_AGENT_DOCS", None)
os.environ["ITURI_INDEX_DOCUMENTS"] = str(ROOT / "index" / "absent.sqlite")

import creer_demo  # noqa: E402

os.environ["ITURI_DONNEES"] = str(creer_demo.creer(ROOT / "donnees" / "demo"))

import app as webapp  # noqa: E402
import uvicorn  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402
from scripted_model import ScriptedClient  # noqa: E402
from webutil import PASSWORD, add, publish  # noqa: E402

from ituri_agent import tools  # noqa: E402
from ituri_agent.agent import IturiAgent  # noqa: E402

assert (tools.build_info() or {}).get("synthetic"), "Screenshots are taken on the invented export only."

CASES = {
    "infections respiratoires": (
        [[("serie", {"maladie": "IRA", "zones": "ALPHA,BRAVO,CHARLIE"})],
         publish(chart="line", x="semaine", y="cas", series="territoire", title="Infections respiratoires aiguës, cas notifiés par semaine")],
        "**Données synthétiques : tous les chiffres et les zones sont inventés.** Les cas d'infections respiratoires aiguës "
        "notifiés semaine par semaine dans trois zones de santé. Ce sont des cas notifiés, pas l'incidence réelle."),
    "paludisme confirmé": (
        [[("serie", {"maladie": "PALUDISME CONF", "zones": "ALPHA,BRAVO,CHARLIE,DELTA,ECHO,FOXTROT,GOLF,HOTEL"})],
         publish(chart="heatmap", x="semaine", y="territoire", series="cas", title="Paludisme confirmé, cas notifiés par zone et par semaine")],
        "**Données synthétiques : tous les chiffres et les zones sont inventés.** La carte de chaleur montre les cas de "
        "paludisme confirmé par zone et par semaine. Une zone cesse de notifier le paludisme confirmé en cours de période : "
        "une case vide est une semaine sans données, pas une semaine sans cas, comme la semaine manquante de Charlie."),
}


# The replies are scripted, so no key is needed; without this the banner would say that the assistant cannot answer.
webapp.has_api_key = lambda: True


class Router(IturiAgent):
    def __init__(self):
        super().__init__(client=ScriptedClient([]))

    def ask(self, question, on_event=None):
        key = next(k for k in CASES if k in question)
        self.client.script, self.client.answer = CASES[key]
        return super().ask(question, on_event)


def launch(p):
    for kw in ({"channel": "chrome"}, {"channel": "msedge"}, {}):
        try:
            return p.chromium.launch(headless=True, **kw)
        except Exception:  # this browser is not installed
            continue
    raise SystemExit("No Chrome, Edge or Chromium for Playwright.")


def shoot(page, path):
    turn = page.locator(".turn").last
    turn.locator("table.data").first.wait_for(timeout=15000)
    if turn.locator(".chart").count():
        turn.locator(".chart svg").first.wait_for(timeout=15000)
    page.wait_for_timeout(600)
    turn.evaluate("e => e.scrollIntoView()")
    # A long answer pushes its chart below the fold: scroll just enough to show the whole chart.
    chart, ask = turn.locator(".chart").first, page.locator("#question").bounding_box()
    box = chart.bounding_box() if turn.locator(".chart").count() else None
    if box and box["y"] + box["height"] > ask["y"] - 24:
        page.mouse.move(ask["x"] + ask["width"] / 2, ask["y"] - 200)
        page.mouse.wheel(0, box["y"] + box["height"] - ask["y"] + 48)
        page.wait_for_timeout(400)
    page.mouse.move(0, 0)
    page.screenshot(path=path)


def main():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    acc = add(webapp.open_accounts(ROOT / "state"), email="demo@example.org", name="Compte de démonstration")
    server = uvicorn.Server(uvicorn.Config(webapp.create_app(acc, Router, ROOT / "state"), host="127.0.0.1", port=port, log_level="error"))
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.05)
    out = REPO / "docs" / "screenshots"
    out.mkdir(parents=True, exist_ok=True)
    try:
        with sync_playwright() as p:
            browser = launch(p)
            page = browser.new_context(viewport={"width": 1320, "height": 900}, device_scale_factor=2).new_page()
            page.goto(f"http://127.0.0.1:{port}")
            page.wait_for_selector("#lock:not([hidden])")
            page.fill("#email", "demo@example.org")
            page.fill("#password", PASSWORD)
            page.click("#lock button[type=submit]")
            page.locator("#examples .example").first.wait_for()
            page.mouse.move(0, 0)  # no hover left on a starter
            page.screenshot(path=out / "home.png")
            page.locator(".welcome-links [data-open=example]").click()
            shoot(page, out / "example.png")
            for name, question in [("weekly-curves", "Comment évoluent les infections respiratoires aiguës à Alpha, Bravo et Charlie ?"),
                                   ("heatmap", "Montre le paludisme confirmé par zone et par semaine.")]:
                page.click("#new-chat")
                page.fill("#question", question)
                page.press("#question", "Enter")
                shoot(page, out / f"{name}.png")
            browser.close()
    finally:
        server.should_exit = True
        time.sleep(0.3)
        shutil.rmtree(ROOT, ignore_errors=True)
    print(f"Screenshots written to {out}")


if __name__ == "__main__":
    main()
