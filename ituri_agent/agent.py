"""The Ituri assistant of the web app: a model with the read-only tools of tools.py over the skill's engine.

The model is reached through the provider layer (llm.py): the Anthropic API by default, or an OpenAI-compatible server
such as a local model. The tool loop is written here, with the same limits for every provider: at most max_tool_rounds
replies from the model per question, seconds_per_question in all (limits.json).

The instructions are system_prompt.md followed by the sections "Forme de la réponse", "Documents de référence" and
"Règles d'interprétation" of the skill's SKILL.md, read from it, so the skill and the web app give the same answer rules. Once the model has
answered, the server checks the answer's figures with the engine's verifier, on the stored results of the question; if
a stated change contradicts its figures, the model is asked once to rewrite the answer. The check is shown under the
answer whatever the model wrote.
"""
from __future__ import annotations

import re
import time
from argparse import Namespace
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from . import __version__, accord, llm, results, suivis, tools
from .moteur_skill import REPO, moteur

SETTINGS = llm.settings_from_env(tools.LIMITS["seconds_per_question"])
PROVIDER = SETTINGS.provider
MODEL = SETTINGS.model
SKILL = REPO / ".claude" / "skills" / "ituri-surveillance" / "SKILL.md"
SECTIONS_DU_SKILL = ("Forme de la réponse", "Documents de référence", "Règles d'interprétation")
MAX_TOKENS = 16000
# Sent once to the model when the check of its answer finds a stated change that its figures contradict.
CORRIGER = ("Le contrôle automatique de ta réponse a trouvé un sens contredit par les chiffres : {phrases} Réécris toute ta "
            "réponse, avec chacune de ces phrases corrigée à partir des résultats des outils ci-dessus, ou l'affirmation "
            "retirée. N'appelle aucun outil.")


def section(texte: str, titre: str) -> str:
    """A "## titre" section of a Markdown text, heading included, up to the next "## " heading."""
    m = re.search(rf"^## {re.escape(titre)}\n.*?(?=^## |\Z)", texte, re.S | re.M)
    if not m:
        raise RuntimeError(f"Section « {titre} » introuvable dans {SKILL}.")
    return m.group(0).strip()


def system_prompt() -> str:
    skill = SKILL.read_text(encoding="utf-8").replace("\r\n", "\n")
    propre = Path(__file__).with_name("system_prompt.md").read_text(encoding="utf-8").strip()
    return "\n\n".join([propre, *(section(skill, t) for t in SECTIONS_DU_SKILL)]) + "\n"


SYSTEM = system_prompt()


@dataclass
class Answer:
    text: str
    tool_calls: list[dict] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    refused: bool = False
    published: dict | None = None
    # The cautions of every tool result of the question, once each: shown whatever the model writes or publishes.
    caveats: list[str] = field(default_factory=list)
    # The engine's figure check of the final answer (verifier), plus "corrige" when the model rewrote it once.
    verification: dict = field(default_factory=dict)
    # What produced the answer: data mode, export, assistant version and commit, model, weeks of the results, version
    # of the document index.
    provenance: dict = field(default_factory=dict)
    tool_outputs: list[str] = field(default_factory=list)
    cache_read_tokens: int = 0
    cache_creation_tokens: int = 0
    # The reference documents the answer cites (tools.cited_documents): title, organisation, year, pages, link.
    documents: list[dict] = field(default_factory=list)
    # Two or three follow-up questions built by the server from the tool calls (suivis.py), none after a refusal.
    followups: list[str] = field(default_factory=list)


def tool_specs() -> list[dict]:
    """The tool definitions as the model receives them: name, description and JSON schema of the arguments."""
    return [{"name": t.name, "description": t.description, "input_schema": t.input_schema} for t in tools.TOOLS]


def run_tool(call: llm.ToolCall) -> tuple[str, bool]:
    """(result text, is an error). A wrong argument comes back from the tool as text it can act on; arguments that do
    not fit the tool's schema, or that could not be read, come back as an error."""
    if call.error:
        return call.error, True
    tool = {t.name: t for t in tools.TOOLS}.get(call.name)
    if tool is None:
        return f"Outil inconnu '{call.name}'. Les outils sont : {', '.join(t.name for t in tools.TOOLS)}.", True
    try:
        return tool.call(call.input), False
    except Exception as e:  # shown to the model, which can correct the call
        return f"Erreur : {e!r}", True


VERIFICATION_KEYS = ("chiffres_controles", "chiffres_non_controles", "non_verifies", "repris_de_la_question_non_verifies", "tous_verifies",
                     "chiffres_unite_non_controlee", "direction_mismatch", "sens_coherent", "changements_controles", "changements_non_controles",
                     "depuis_documents", "chiffres_depuis_documents", "documents_sans_attribution", "documents_et_tables_meme_phrase", "bilan")


def verify(text: str, question: str) -> dict:
    """The engine's figure check of an answer, against the stored results and document searches of this question only
    (the question, the earlier turns and the instructions are not sources). A figure found only in a document passage
    is listed apart (depuis_documents), not as a verified figure of the tables."""
    ids, searches = list(tools.RESULTS), list(tools.DOCUMENTS)
    if ids:
        out = moteur.verifier(tools.donnees(), Namespace(ids=ids + searches, texte=text, question=question))
    else:
        out = moteur.verifier_chiffres(text, [], question, [r for _, r in moteur.charger_recherches(searches)])
    return {"ids": ids, "recherches": searches, **{k: out[k] for k in VERIFICATION_KEYS}, "corrige": False}


def followups() -> list[str]:
    """The follow-up questions of this question's tool calls and results (suivis.py): disease names and weeks from the
    export, nothing else."""
    try:
        d = tools.donnees()
        maladies, semaine_max = {c: m["nom"] for c, m in d.maladies.items()}, d.semaine_max
    except moteur.Erreur:
        maladies, semaine_max = {}, None
    publie = tools.PUBLISHED[0].get("result_id") if tools.PUBLISHED else None
    return suivis.proposer(list(tools.RESULTS.values()), list(tools.TRACE), maladies, semaine_max, publie)


def provenance(model: str, provider: str) -> dict:
    """What produced an answer: names, dates and versions only, never a value of the tables."""
    p: dict = {"donnees": "aucune", "modele": model, "fournisseur": provider}
    try:
        p.update(tools.donnees().provenance)
    except moteur.Erreur:
        p["assistant"] = {"commit": moteur.commit_assistant()}
    p["assistant"] = {**p.get("assistant", {}), "version": __version__}
    p["periodes"] = list(dict.fromkeys(x for r in tools.RESULTS.values() for x in moteur.periode_du_resultat(r.get("filters") or {})))
    p["index_documents"] = tools.index_version()
    return p


class IturiAgent:
    """Multi-turn assistant. Each question runs a tool loop; earlier questions and answers are kept as conversation
    history (from the server's copy of the chat) so follow-ups ("et à Bravo ?") work."""

    def __init__(self, client=None, max_iterations: int | None = None, provider: llm.Provider | None = None):
        # client: an Anthropic client to use as is (tests). A stalled request must not outlive the time allowed for a
        # question: the provider's timeout is seconds_per_question unless ITURI_AGENT_TIMEOUT says less.
        self.provider = provider or llm.make(SETTINGS, client)
        # Real data go only to a provider the data-sharing agreement allows; the engine refuses them without one.
        if tools.export_present():
            accord.exiger_fournisseur(tools.ouvrir(), self.provider.name, self.provider.base_url)
        self.client = client
        self.max_iterations = max_iterations or tools.LIMITS["max_tool_rounds"]
        self.history: list[dict] = []

    def ask(self, question: str, on_event: Callable[[dict], None] | None = None) -> Answer:
        tools.begin_question(on_event)
        deadline = time.monotonic() + tools.LIMITS["seconds_per_question"]
        messages = self.history + [{"role": "user", "content": question}]
        specs = tool_specs()
        last, usage, timed_out, rounds = None, llm.Usage(), False, 0

        def add(reply: llm.Reply) -> None:
            for k in ("input_tokens", "output_tokens", "cache_read_tokens", "cache_creation_tokens"):
                setattr(usage, k, getattr(usage, k) + getattr(reply.usage, k))

        while rounds < self.max_iterations:
            reply = self.provider.complete(SYSTEM, messages, specs, MAX_TOKENS)
            rounds += 1
            last = reply
            add(reply)
            if time.monotonic() > deadline:
                timed_out = True
                break
            if reply.stop_reason == "pause_turn":  # the server has not finished the turn: send it back as it is
                messages = messages + self.provider.assistant_turn(reply)
                continue
            if reply.stop_reason != "tool_use" or not reply.tool_calls:
                break
            outputs = [(call, *run_tool(call)) for call in reply.tool_calls]
            messages = messages + self.provider.assistant_turn(reply) + self.provider.tool_results(outputs)

        if last is None:
            return Answer("Aucune réponse du modèle.")
        refused = last.stop_reason == "refusal"
        if refused:
            text = "Le modèle a refusé cette demande."
        else:
            text = last.text.strip()
            if last.stop_reason == "max_tokens":
                text += "\n\n[Réponse coupée à la limite de longueur.]"
            elif timed_out or last.stop_reason == "tool_use":
                # A question that uses up its time or its tool rounds says so rather than end on nothing.
                text = (text + "\n\n[Arrêt à la limite prévue pour une question : précisez-la et reposez-la.]").strip()
        checked: dict = {}
        if text and not refused:
            checked = verify(text, question)
            if checked["direction_mismatch"] and last.stop_reason == "end_turn" and time.monotonic() < deadline:
                text, checked = self._correct(messages, last, text, checked, question, specs, add)
        # Keep only the question and the final answer in the history (append-only).
        self.history += [{"role": "user", "content": question}, {"role": "assistant", "content": text or "(aucun texte)"}]
        published = tools.PUBLISHED[0] if tools.PUBLISHED else results.default_publication(tools.RESULTS, tools.LIMITS)
        return Answer(text, list(tools.TRACE), usage.input_tokens, usage.output_tokens, refused, published, list(tools.CAVEATS), checked,
                      provenance(self.provider.model, self.provider.name), list(tools.OUTPUTS), usage.cache_read_tokens, usage.cache_creation_tokens,
                      tools.cited_documents(text), [] if refused else followups())

    def _correct(self, messages, last, text, checked, question, specs, add) -> tuple[str, dict]:
        """Ask the model once to rewrite an answer whose stated change contradicts its figures. The rewrite is kept only
        if it has text, calls no tool and leaves fewer contradictions."""
        phrases = " ".join(f"« {d['phrase']} » (de {d['de']} à {d['a']}, écrit : {d['sens_ecrit']}, chiffres : {d['sens_des_chiffres']})."
                           for d in checked["direction_mismatch"])
        retry = messages + self.provider.assistant_turn(last) + [{"role": "user", "content": CORRIGER.format(phrases=phrases)}]
        reply = self.provider.complete(SYSTEM, retry, specs, MAX_TOKENS)
        add(reply)
        new = reply.text.strip()
        if not new or reply.tool_calls or reply.stop_reason != "end_turn":
            return text, checked
        again = verify(new, question)
        if len(again["direction_mismatch"]) >= len(checked["direction_mismatch"]):
            return text, checked
        return new, {**again, "corrige": True}

    def reset(self) -> None:
        self.history.clear()
