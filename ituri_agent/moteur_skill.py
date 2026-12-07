"""The skill's engine, loaded where it lives: .claude/skills/ituri-surveillance/scripts/ituri.py.

It stays the single engine of the Claude Code skill and of the web app, so the masking of small death counts, the
allowed columns, the agreement lock for real data, the stored results and the figure check (verifier) are the same
code in both. This module only loads it once and opens the export.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CHEMIN = REPO / ".claude" / "skills" / "ituri-surveillance" / "scripts" / "ituri.py"
NOM = "ituri_moteur"


def _charger():
    if NOM in sys.modules:
        return sys.modules[NOM]
    spec = importlib.util.spec_from_file_location(NOM, CHEMIN)
    module = importlib.util.module_from_spec(spec)
    sys.modules[NOM] = module
    spec.loader.exec_module(module)
    return module


moteur = _charger()
Erreur = moteur.Erreur


def dossier() -> Path:
    """The export folder, chosen by the engine (ITURI_DONNEES, else data/reelles with an agreement file, else
    data/synthetic)."""
    return moteur.dossier_donnees()


def export_present() -> bool:
    return (dossier() / "catalogue.json").is_file()


def ouvrir():
    """The export, opened by the engine: real data only with a valid agreement (moteur.verifier_accord), anything not
    marked synthetic or real refused. Raises moteur.Erreur with the reason."""
    return moteur.Donnees(dossier())
