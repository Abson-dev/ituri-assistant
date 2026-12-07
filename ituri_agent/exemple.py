"""A fixed example of an answer, written by the server from the export: no model, no API key, no cost.

It shows a new user what an answer looks like (the text, the chart, the cautions, the check of the figures, the
sources and the trace) before anything is spent. Its figures come from the engine's classement, as the assistant's
would, so it follows the export after each run of the pipeline; death totals that include masked values are given as
ranges, never as exact values.
"""
from __future__ import annotations

from . import tools
from .agent import provenance, verify
from .moteur_skill import moteur

MALADIE = "IRA"
SEMAINES = 4
TOP = 5


def nombre(x: float, decimales: int = 0) -> str:
    """French writing: narrow no-break space between thousands, decimal comma."""
    texte = f"{x:,.{decimales}f}".replace(",", " ").replace(".", ",")
    return texte


def _maladie(d) -> str:
    """IRA, or the disease with the most cases over the period (the export may not hold IRA)."""
    if MALADIE in d.maladies:
        return MALADIE
    totaux: dict[str, float] = {}
    debut = max(1, d.semaine_max - SEMAINES + 1)
    for ligne in d.table("observations"):
        if int(ligne["semaine"]) >= debut:
            totaux[ligne["maladie"]] = totaux.get(ligne["maladie"], 0.0) + float(ligne["cas"])
    if not totaux:
        raise moteur.Erreur("Aucune ligne dans les dernières semaines de l'export : pas d'exemple possible.")
    return max(sorted(totaux), key=lambda m: totaux[m])


def de_la_maladie(nom: str, code: str) -> str:
    """The disease after "cas": d'infections respiratoires aiguës (IRA), de rougeole (ROUGEOLE)."""
    nom = nom[:1].lower() + nom[1:]
    article = "d'" if nom[:1] in "aeéèêiouyh" else "de "
    return f"{article}{nom} ({code})"


def _deces(ligne: dict) -> str:
    if ligne.get("deces") is not None:
        return f"{nombre(ligne['deces'])} décès"
    return (f"entre {nombre(ligne['deces_min'])} et {nombre(ligne['deces_max'])} décès (fourchette : le total inclut "
            f"{ligne['deces_cellules_masquees']} semaine(s) aux décès masqués)")


def build() -> dict:
    """The example as the web app shows an answer: question, text, published chart, cautions, check, sources, trace."""
    tools.begin_question()
    d = tools.donnees()
    code = _maladie(d)
    nom = d.maladies[code]["nom"]
    fin = d.semaine_max
    debut = max(1, fin - SEMAINES + 1)
    top = min(TOP, len(d.zones))
    sortie = tools.classement.call({"maladie": code, "de": debut, "a": fin, "top": top, "mesure": "cas"})
    rid = next(iter(tools.RESULTS), None)
    if rid is None:
        raise moteur.Erreur(f"Exemple impossible : {sortie}")
    r = tools.RESULTS[rid]
    question = f"Quelles zones de santé ont notifié le plus de cas {de_la_maladie(nom, code)} sur les {fin - debut + 1} dernières semaines ?"
    bandeau = ("Données synthétiques : aucune valeur n'est réelle." if r["source"]["synthetique"] is True
               else "Données réelles : réponse à vérifier par une personne, à ne pas diffuser sans validation.")
    lignes = [bandeau, "",
              "Exemple fixe : le serveur a écrit cette réponse à partir des tables, sans modèle et sans coût. Posez votre propre "
              "question ci-dessous.", "",
              f"De S{debut} à S{fin}, les {len(r['rows'])} zones de santé qui ont notifié le plus de cas {de_la_maladie(nom, code)} sont :", ""]
    for ligne in r["rows"]:
        completude = ("" if ligne["semaines_rapportees"] >= ligne["semaines_periode"]
                      else f", attention : {ligne['semaines_rapportees']} semaine(s) rapportée(s) sur {ligne['semaines_periode']}")
        lignes.append(f"- **{ligne['zone']}** : {nombre(ligne['cas'])} cas notifiés, soit {nombre(ligne['taux_100k'], 1)} pour 100 000 "
                      f"habitants, et {_deces(ligne)}{completude}.")
    lignes += ["",
               "Ce sont des cas notifiés par la surveillance, pas l'incidence réelle : ils dépendent des consultations et du "
               "rapportage. Le classement par taux peut différer du classement par cas. Une semaine avec moins de "
               f"{d.seuil_deces} décès dans une zone est masquée, et un total qui en inclut est donné en fourchette. Ces "
               "chiffres décrivent la période ; ils n'en expliquent pas les causes.", "",
               f"Sources : {r['source']['fichier']} (empreinte {r['source']['sha256'][:12]}), classement {code} de S{debut} à S{fin}, "
               f"resultat_id {rid}."]
    text = "\n".join(lignes)
    tools.publish_result.call({"result_id": rid, "chart": "bar", "x": "zone", "y": "cas",
                               "title": f"Cas {de_la_maladie(nom, code)} notifiés, S{debut} à S{fin}", "note": "Cas notifiés, par zone de santé."})
    prov = {**provenance("aucun (exemple fixe)", "aucun"), "modele": "aucun (exemple fixe)"}
    return {"example": True, "question": question, "text": text, "published": tools.PUBLISHED[0] if tools.PUBLISHED else None,
            "tool_calls": list(tools.TRACE), "verification": verify(text, question), "provenance": prov,
            "tool_outputs": list(tools.OUTPUTS), "caveats": list(tools.CAVEATS)}
