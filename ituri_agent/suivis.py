"""Follow-up questions suggested under an answer, built by the server from the tool calls of that answer: no model call.

Each suggestion is a question that the tools can answer (a series, a ranking, the situation of a week, the reporting
of the zones), on the disease, zones and weeks of the results just read: after a ranking, the series of the top zone;
after a province series, the ranking of the zones; after a search of the documents, a data question on the disease it
names. They ask for cases and reporting only, never for deaths (masked in a zone-week under the threshold), causes,
forecasts or recommendations, and none repeats a result the answer already has. In French, the language of the app.
"""
from __future__ import annotations

import re
import unicodedata

MAX = 3
QUATRE_SEMAINES = 4
MOTS_RAPPORTAGE = {"completude", "rapportage", "promptitude", "completeness", "reporting", "timeliness"}


def sans_accent(texte: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", texte or "") if not unicodedata.combining(c)).casefold()


def de_la_maladie(nom: str, code: str) -> str:
    """The disease after "cas": d'infections respiratoires aiguës (IRA), de rougeole (ROUGEOLE)."""
    nom = nom[:1].lower() + nom[1:]
    article = "d'" if nom[:1] in "aeéèêiouyh" else "de "
    return f"{article}{nom} ({code})"


def periode(de: int, a: int) -> str:
    return f"en S{a}" if de == a else f"de S{de} à S{a}"


class Suivis:
    """The suggestions of one answer, in order, without repeats and without the results the answer already has."""

    def __init__(self, maladies: dict[str, str], deja: set[tuple]):
        self.maladies, self.deja = maladies, deja
        self.questions: dict[tuple, str] = {}

    def dm(self, code: str) -> str:
        return de_la_maladie(self.maladies.get(code, code), code)

    def ajouter(self, cle: tuple, question: str) -> None:
        if cle not in self.deja and cle not in self.questions:
            self.questions[cle] = question

    def classement(self, m: str, de: int, a: int, mesure: str = "cas") -> None:
        if mesure == "taux":
            q = f"Quelles zones de santé ont le plus fort taux de cas {self.dm(m)} pour 100 000 habitants {periode(de, a)} ?"
        else:
            q = f"Quelles zones de santé ont notifié le plus de cas {self.dm(m)} {periode(de, a)} ?"
        self.ajouter(("classement", m, de, a, mesure), q)

    def serie(self, m: str, de: int, a: int, zone: tuple[str, str] | None = None) -> None:
        if zone is None:
            self.ajouter(("serie", m, "province", de, a), f"Comment ont évolué les cas {self.dm(m)} dans la province {periode(de, a)} ?")
        else:
            code, nom = zone
            self.ajouter(("serie", m, (code,), de, a), f"Comment ont évolué les cas {self.dm(m)} dans la zone de santé {nom} {periode(de, a)} ?")

    def qualite(self, s: int, zone: tuple[str, str] | None = None) -> None:
        if zone is None:
            self.ajouter(("qualite", s, "toutes"), f"Quel a été le rapportage des zones de santé en S{s} ?")
        else:
            self.ajouter(("qualite", s, zone[0]), f"Quel a été le rapportage de la zone de santé {zone[1]} en S{s} ?")

    def situation(self, s: int | None) -> None:
        quand = f"de S{s}" if s else "de la dernière semaine"
        self.ajouter(("situation", s), f"Quelle est la situation épidémiologique {quand} : maladies, alertes et zones absentes ?")


def cle_du_resultat(r: dict) -> tuple | None:
    """The key of a stored result, as the suggestions use it, to leave out what the answer already has."""
    f = r.get("filters") or {}
    outil = r.get("tool")
    if outil == "serie":
        zones = f.get("zones")
        return ("serie", f.get("maladie"), "province" if zones in (None, "province") else tuple(zones), f.get("de"), f.get("a"))
    if outil == "classement":
        return ("classement", f.get("maladie"), f.get("de"), f.get("a"), f.get("mesure", "cas"))
    if outil == "situation":
        return ("situation", f.get("semaine"))
    if outil == "qualite":
        return ("qualite", f.get("semaine"), f.get("zone", "toutes"))
    return None


def paludisme_confirme(maladies: dict[str, str]) -> str | None:
    return next((c for c, n in maladies.items() if "paludisme confirme" in sans_accent(n)), None)


def maladie_citee(texte: str, maladies: dict[str, str]) -> str | None:
    """The disease a search names: its whole name, else its code as a word, else the first word of one name only
    ("paludisme" alone names two diseases, and so none)."""
    t = " ".join(re.findall(r"[^\W_]+", sans_accent(texte)))
    if not t:
        return None
    mots = set(t.split())
    for code, nom in maladies.items():
        if sans_accent(nom) in t:
            return code
    for code in maladies:
        if set(re.findall(r"[^\W_]+", sans_accent(code))) <= mots:
            return code
    premiers = [code for code, nom in maladies.items() if (re.findall(r"[^\W_]+", sans_accent(nom)) or [""])[0] in mots]
    return premiers[0] if len(premiers) == 1 else None


def du_resultat(s: Suivis, r: dict, maladies: dict[str, str]) -> None:
    f, lignes, outil = r.get("filters") or {}, r.get("rows") or [], r.get("tool")
    if outil == "classement":
        m, de, a = f["maladie"], f["de"], f["a"]
        if lignes and lignes[0].get("code_zone"):
            s.serie(m, de, a, (lignes[0]["code_zone"], lignes[0].get("zone") or lignes[0]["code_zone"]))
        s.classement(m, de, a, "cas" if f.get("mesure") == "taux" else "taux")
        s.serie(m, de, a)
    elif outil == "serie":
        m, de, a = f["maladie"], f["de"], f["a"]
        if f.get("zones") in (None, "province"):
            s.classement(m, de, a)
            s.qualite(a)
        else:
            s.serie(m, de, a)
            s.classement(m, de, a)
            premiere = next((x for x in lignes if x.get("code_zone")), None)
            if premiere:
                s.qualite(a, (premiere["code_zone"], premiere.get("territoire") or premiere["code_zone"]))
    elif outil == "situation":
        sem = f["semaine"]
        avec_cas = [x for x in lignes if isinstance(x.get("cas_semaine"), int | float) and x.get("code")]
        if avec_cas:
            haut = max(avec_cas, key=lambda x: x["cas_semaine"])["code"]
            s.classement(haut, sem, sem)
            s.serie(haut, 1, sem)
        s.qualite(sem)
    elif outil == "qualite":
        sem = f["semaine"]
        s.situation(sem)
        palu = paludisme_confirme(maladies)
        moins = next((x for x in lignes if x.get("code_zone")), None)
        if palu and moins:
            s.serie(palu, max(1, sem - QUATRE_SEMAINES + 1), sem, (moins["code_zone"], moins.get("zone") or moins["code_zone"]))


def des_documents(s: Suivis, appels: list[dict], maladies: dict[str, str], semaine_max: int | None) -> None:
    """A data question related to the searches of the documents: the disease they name, the reporting they ask about,
    else the situation of the last week."""
    textes = [str(c.get("args", {}).get(k, "")) for c in appels if c.get("tool") in ("search_documents", "list_documents")
              for k in ("query", "topic")]
    if not any(textes) or not maladies or not semaine_max:
        return
    texte = " ".join(textes)
    m = maladie_citee(texte, maladies)
    if m:
        s.serie(m, 1, semaine_max)
    if MOTS_RAPPORTAGE & set(re.findall(r"[^\W_]+", sans_accent(texte))):
        s.qualite(semaine_max)
    if not s.questions:
        s.situation(None)


def proposer(resultats: list[dict], appels: list[dict], maladies: dict[str, str], semaine_max: int | None,
             publie: str | None = None) -> list[str]:
    """Two or three follow-up questions for an answer, from its stored results (tools.RESULTS, the published one first,
    then the latest), its tool calls (tools.TRACE) and the names of the diseases of the export. None without a result
    or a search to build on."""
    deja = {k for r in resultats if (k := cle_du_resultat(r))}
    s = Suivis(maladies, deja)
    ordre = sorted(reversed(resultats), key=lambda r: r.get("id") != publie) if publie else list(reversed(resultats))
    for r in ordre:
        try:
            du_resultat(s, r, maladies)
        except (KeyError, TypeError):  # a result without the filters it should have gives no suggestion
            continue
    if not resultats:
        des_documents(s, appels, maladies, semaine_max)
        if not s.questions and maladies and semaine_max and any(c.get("tool") == "catalogue" for c in appels):
            s.situation(None)
    return list(s.questions.values())[:MAX]
