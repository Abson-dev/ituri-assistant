"""Which model providers the data-sharing agreement allows, for the web app.

The agreement itself is checked by the engine (moteur.verifier_accord), the same code as for the Claude Code skill:
real data are read only while accord.local.json (or the file named by ITURI_ACCORD) is complete and in force. The web
app adds one rule, as mdo-niger-assistant does: the agreement names the model providers that may receive the data in
allowed_model_providers. "anthropic" is Anthropic (the skill through a Claude subscription, the web app through the
API); "local" is a model served on the premises (a base URL whose host is this computer, or a host listed in
local_model_hosts). An agreement without the list covers Anthropic only. Real data are refused with any other provider.
Synthetic data never need an agreement.
"""
from __future__ import annotations

import json
from urllib.parse import urlparse

from .moteur_skill import moteur

LOOPBACK = {"localhost", "127.0.0.1", "::1"}
ANTHROPIC_HOSTS = {"api.anthropic.com"}
REFUS = "Refus : données réelles"


def lire_accord() -> dict:
    """The agreement, once the engine has found it complete and in force (moteur.Erreur otherwise)."""
    moteur.verifier_accord()
    return json.loads(moteur.chemin_accord().read_text(encoding="utf-8"))


def verifier_fournisseur(accord: dict, fournisseur: str, base_url: str = "") -> None:
    """Refuse a model provider the agreement does not allow: moteur.Erreur with the reason."""
    autorises = accord.get("allowed_model_providers", ["anthropic"])
    if not isinstance(autorises, list):
        raise moteur.Erreur(f"{REFUS} : allowed_model_providers doit être une liste, par exemple [\"anthropic\"] ou [\"local\"].")
    hote = (urlparse(base_url).hostname or "").lower() if base_url else ""
    locaux = LOOPBACK | {str(h).lower() for h in accord.get("local_model_hosts", [])}
    if fournisseur == "anthropic":
        if "anthropic" not in autorises:
            raise moteur.Erreur(f"{REFUS} : l'accord ne permet pas l'envoi à l'API d'Anthropic (allowed_model_providers).")
        if hote and hote not in ANTHROPIC_HOSTS:
            raise moteur.Erreur(f"{REFUS} : ITURI_AGENT_BASE_URL envoie les requêtes Anthropic à {hote}, que l'accord ne nomme pas.")
        return
    if hote in locaux or hote.endswith(".localhost"):
        if "local" not in autorises:
            raise moteur.Erreur(f"{REFUS} : l'accord ne permet pas un modèle local (ajouter \"local\" à allowed_model_providers).")
        return
    raise moteur.Erreur(f"{REFUS} : le serveur de modèle {hote or base_url or '(aucun)'} n'est ni ce poste ni un hôte de "
                        "local_model_hosts, et l'accord ne permet aucun autre fournisseur.")


def exiger_fournisseur(donnees, fournisseur: str, base_url: str = "") -> None:
    """Stop unless the export is synthetic, or the agreement is valid and allows this provider. donnees: an export
    opened by the engine (which has already refused real data without a valid agreement)."""
    if donnees.catalogue.get("synthetique") is True:
        return
    verifier_fournisseur(lire_accord(), fournisseur, base_url)
