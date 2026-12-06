"""Delete the real data of this computer, for example when the agreement ends or is withdrawn.

Removes the real export (data/reelles/) and the stored tool results (data/resultats/). Synthetic data stays.
Published files in outputs/ are not touched: delete or archive them as the agreement requires.

    python export/purger.py
    python export/purger.py --donnees path/to/real/export   # another real export folder (ITURI_DONNEES)

Kept apart from the agent's tool on purpose: in usage mode the agent cannot run it.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]


def purger(reelles: Path, resultats: Path) -> list[str]:
    """Delete the real export and the results folder; return what was deleted. Refuses a synthetic export."""
    catalogue = reelles / "catalogue.json"
    if catalogue.is_file() and json.loads(catalogue.read_text(encoding="utf-8")).get("synthetique") is True:
        raise SystemExit(f"{reelles} holds a synthetic export: nothing to purge there.")
    supprime = []
    for dossier in (reelles, resultats):
        if dossier.exists():
            shutil.rmtree(dossier)
            supprime.append(str(dossier))
    return supprime


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--donnees", type=Path, default=Path(os.environ.get("ITURI_DONNEES", RACINE / "data" / "reelles")))
    a = p.parse_args()
    supprime = purger(a.donnees, a.donnees.parent / "resultats")
    print("Supprimé : " + ", ".join(supprime) if supprime else "Rien à supprimer.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
