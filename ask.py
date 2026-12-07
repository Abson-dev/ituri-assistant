"""Ask the web app's agent from the command line, with the same tools, checks and limits, without accounts.

    python ask.py "Quelles zones de santé ont été les plus touchées par les IRA sur les quatre dernières semaines ?"
    python ask.py            questions one after another, as a conversation (an empty line ends it)
    python ask.py --exemple  the fixed example, without model or API key

It needs ANTHROPIC_API_KEY, or another provider (ITURI_AGENT_PROVIDER, see README.md), except for --exemple. Real data
are used only with a valid agreement that allows the provider, as in the web app.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from ituri_agent import llm  # noqa: E402
from ituri_agent.moteur_skill import moteur  # noqa: E402


def show(text: str, verification: dict, caveats: list[str], published: dict | None) -> None:
    print(text.strip() or "(pas de réponse écrite)")
    if published:
        print(f"\n[Tableau publié : {published['title']}, {published['row_count']} lignes, {published['result_id']}]")
    if caveats:
        print("\nÀ lire avec prudence :")
        for c in caveats:
            print(f"- {c}")
    if verification:
        print(f"\nContrôle des chiffres : {verification['bilan']}")
        for d in verification.get("direction_mismatch", []):
            print(f"- Sens contredit : « {d['phrase']} »")


def main(argv: list[str]) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        if argv[:1] == ["--exemple"]:
            from ituri_agent import exemple

            e = exemple.build()
            print(f"Question : {e['question']}\n")
            show(e["text"], e["verification"], e["caveats"], e["published"])
            return 0
        from ituri_agent.agent import IturiAgent

        agent = IturiAgent()
        questions = [" ".join(argv)] if argv else iter(lambda: input("\nQuestion : ").strip(), "")
        for q in questions:
            a = agent.ask(q, on_event=lambda ev: print(f"  · {ev['tool']} {ev['args']}", file=sys.stderr))
            show(a.text, a.verification, a.caveats, a.published)
    except (moteur.Erreur, llm.ProviderError) as e:
        print(e, file=sys.stderr)
        return 2
    except (EOFError, KeyboardInterrupt):
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
