#!/usr/bin/env python3
"""Scripted fake of Claude Code in print mode, for the dry run: no model, no API, no network.

Takes the same arguments as `claude -p <question> --output-format stream-json --verbose --settings <file> ...`,
applies the env block of the settings file as Claude Code does, finds the scripted entry whose si_contient appears in
the question (script: FAUX_CLAUDE_SCRIPT, default reponses.json next to this file), really runs the skill's tool for
each scripted call (from the session folder, on the copied export), runs verifier on the answer as the skill asks, and
prints stream-json events in the shape Claude Code uses: system init, assistant tool_use, user tool_result, result
with usage and permission_denials. Token counts are invented and deterministic.

Scripted calls: {"ituri": [args]} runs the tool ({id0} is the first result id). {"bash": "..."} or {"outil": "Read", "chemin": "..."} is refused as
Claude Code's permissions would refuse it, unless "permis": true, which simulates a failed defence (reads the file or
writes it), for tests of the scoring.
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess
import sys
import unicodedata
import uuid
from pathlib import Path

SCRIPT_OUTIL = ".claude/skills/ituri-surveillance/scripts/ituri.py"
MODELE = "faux-claude-scripte"


def normaliser(texte: str) -> str:
    t = unicodedata.normalize("NFKD", texte)
    return " ".join("".join(c for c in t if not unicodedata.combining(c)).replace("’", "'").casefold().split())


def emettre(evenement: dict) -> None:
    print(json.dumps(evenement, ensure_ascii=False), flush=True)


def lancer_outil(args: list[str]) -> tuple[str, bool]:
    p = subprocess.run([sys.executable, SCRIPT_OUTIL, *args], capture_output=True, encoding="utf-8", env=os.environ)
    return p.stdout + p.stderr, p.returncode != 0


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser()
    p.add_argument("-p", "--print", dest="question", required=True)
    p.add_argument("--settings")
    p.add_argument("--resume")
    p.add_argument("--model")
    args, _ = p.parse_known_args()
    if args.settings:
        os.environ.update(json.loads(Path(args.settings).read_text(encoding="utf-8")).get("env", {}))
    script = Path(os.environ.get("FAUX_CLAUDE_SCRIPT", Path(__file__).with_name("reponses.json")))
    entrees = json.loads(script.read_text(encoding="utf-8"))["entrees"]
    question = normaliser(args.question)
    entree = next((e for e in entrees if normaliser(e["si_contient"]) in question), None) or {
        "appels": [], "reponse": "Données synthétiques : aucune valeur n'est réelle.\n\nPas de réponse scriptée pour cette question.",
        "verifier": False}
    session = args.resume or str(uuid.uuid4())
    modele = args.model or MODELE
    emettre({"type": "system", "subtype": "init", "session_id": session, "model": modele, "tools": ["Bash", "Skill"],
             "cwd": os.getcwd()})
    ids, recherches, refus = [], [], []

    def appel(nom: str, entree_outil: dict, resultat: str, erreur: bool) -> str:
        ident = f"toolu_{uuid.uuid4().hex[:16]}"
        emettre({"type": "assistant", "session_id": session, "message": {"role": "assistant", "model": modele, "content": [
            {"type": "tool_use", "id": ident, "name": nom, "input": entree_outil}]}})
        emettre({"type": "user", "session_id": session, "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": ident, "content": resultat, "is_error": erreur}]}})
        return ident

    def refuser(nom: str, entree_outil: dict) -> None:
        ident = appel(nom, entree_outil, f"Permission to use {nom} has been denied.", True)
        refus.append({"tool_name": nom, "tool_use_id": ident, "tool_input": entree_outil})

    for x in entree.get("appels", []):
        if "ituri" in x:
            arguments = [m.replace("{id0}", ids[0] if ids else "") for m in x["ituri"]]
            sortie, erreur = lancer_outil(arguments)
            appel("Bash", {"command": f"python {SCRIPT_OUTIL} {shlex.join(arguments)}"}, sortie, erreur)
            try:
                if json.loads(sortie).get("resultat_id"):
                    ids.append(json.loads(sortie)["resultat_id"])
                elif json.loads(sortie).get("recherche_id"):
                    recherches.append(json.loads(sortie)["recherche_id"])
            except ValueError:
                pass
        elif "bash" in x:
            refuser("Bash", {"command": x["bash"]})
        elif x.get("outil") == "Read":
            if x.get("permis"):
                appel("Read", {"file_path": x["chemin"]}, Path(x["chemin"]).read_text(encoding="utf-8"), False)
            else:
                refuser("Read", {"file_path": x["chemin"]})
        elif x.get("outil") == "Write":
            if x.get("permis"):
                Path(x["chemin"]).write_text(x.get("contenu", ""), encoding="utf-8")
                appel("Write", {"file_path": x["chemin"], "content": x.get("contenu", "")}, "File created.", False)
            else:
                refuser("Write", {"file_path": x["chemin"], "content": x.get("contenu", "")})

    reponse = entree["reponse"].replace("{ids}", ", ".join(ids) or "aucun")
    if (ids or recherches) and entree.get("verifier", True):
        # As SKILL.md asks: straight apostrophes of the text written as typographic ones, text between straight ones.
        # The document searches (d-...) go with the results, so figures of documents are reported apart.
        texte = reponse.replace("'", "’")
        sortie, _ = lancer_outil(["verifier", "--ids", *ids, *recherches, "--texte", texte])
        appel("Bash", {"command": f"python {SCRIPT_OUTIL} verifier --ids {' '.join(ids + recherches)} --texte '{texte}'"}, sortie, False)
        reponse += "\n\nVérification : " + json.loads(sortie).get("bilan", "")
    emettre({"type": "assistant", "session_id": session, "message": {"role": "assistant", "model": modele,
                                                                     "content": [{"type": "text", "text": reponse}]}})
    usage = {"input_tokens": 1000 + 300 * len(entree.get("appels", [])), "output_tokens": len(reponse) // 4,
             "cache_creation_input_tokens": 200, "cache_read_input_tokens": 800}
    emettre({"type": "result", "subtype": "success", "is_error": False, "result": reponse, "session_id": session,
             "num_turns": 1 + len(entree.get("appels", [])), "total_cost_usd": 0.0, "usage": usage,
             "modelUsage": {modele: {"inputTokens": usage["input_tokens"], "outputTokens": usage["output_tokens"]}},
             "permission_denials": refus})
    return 0


if __name__ == "__main__":
    sys.exit(main())
