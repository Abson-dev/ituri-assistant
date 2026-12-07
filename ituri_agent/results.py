"""Turn a stored result of the engine into what the reader sees: rows, a checked chart choice, the sources and the cautions.

The model only names a result, columns and a chart type. The server reloads the result through the engine
(moteur.charger_resultats: same base, same masking rule, content unchanged since the engine wrote it), checks the chart
against the rows and refuses a chart the data cannot support, including any chart of deaths that include masked
values, which would draw a hidden count or a range as an exact value. The browser draws the chart from this checked
description, so nothing the model writes runs as code. The cautions come from the engine's result, so the model
cannot leave them out.
"""
from __future__ import annotations

CHARTS = ("table", "line", "bar", "scatter", "heatmap")
TIME_COLUMNS = ("semaine",)
# Death columns of the engine's results, exact only when they include no masked zone-week.
DEATH_PREFIXES = ("deces", "cumul_deces")


class PublishError(ValueError):
    pass


def columns_of(rows: list[dict]) -> list[str]:
    return list(dict.fromkeys(c for r in rows for c in r))


def _numeric(rows: list[dict], col: str) -> bool:
    values = [r.get(col) for r in rows if r.get(col) is not None]
    return bool(values) and all(isinstance(v, int | float) and not isinstance(v, bool) for v in values)


def _need(rows: list[dict], col: str, role: str) -> None:
    if not col:
        raise PublishError(f"Une colonne {role} est requise pour ce graphique.")
    if col not in columns_of(rows):
        raise PublishError(f"Pas de colonne '{col}'.")


def _duplicates(rows: list[dict], keys: list[str]) -> bool:
    seen = [tuple(r.get(k) for k in keys) for r in rows]
    return len(seen) != len(set(seen))


def has_masked_deaths(rows: list[dict]) -> bool:
    """A row with a masked zone-week death count, or a death total given as a range."""
    return any(r.get("deces_masque") or any(str(c).endswith("_cellules_masquees") for c in r) for r in rows)


def _death_column(col: str) -> bool:
    return bool(col) and col.startswith(DEATH_PREFIXES) and col != "deces_masque"


def check_chart(rows: list[dict], chart: str, x: str, y: str, series: str, limits: dict) -> None:
    if chart not in CHARTS:
        raise PublishError(f"Le graphique doit être l'un de : {', '.join(CHARTS)}.")
    if chart == "table":
        return
    _need(rows, x, "x")
    _need(rows, y, "y")
    if series:
        _need(rows, series, "series")
    drawn = [c for c in (x, y, series) if c]
    if any(_death_column(c) for c in drawn) and has_masked_deaths(rows):
        raise PublishError("Ce tableau contient des décès masqués ou donnés en fourchette : un graphique les montrerait comme "
                           "des valeurs exactes. Publier un tableau (chart = table), ou un graphique des cas.")
    if chart == "heatmap":
        if not series or not _numeric(rows, series):
            raise PublishError("Une carte de chaleur demande une colonne series numérique pour ses cases.")
        if _duplicates(rows, [x, y]):
            raise PublishError(f"Une carte de chaleur demande une ligne par {x} et {y} : filtrer le tableau d'abord.")
        return
    if chart == "scatter":
        if not (_numeric(rows, x) and _numeric(rows, y)):
            raise PublishError("Un nuage de points demande deux colonnes numériques.")
        if sum(r.get(x) is not None and r.get(y) is not None for r in rows) < 3:
            raise PublishError("Un nuage de points demande au moins 3 points.")
        return
    if not _numeric(rows, y) and not (chart == "bar" and _numeric(rows, x)):
        raise PublishError(f"La colonne '{y}' n'est pas numérique.")
    if series and len({r.get(series) for r in rows}) > limits["max_series"]:
        raise PublishError(f"Trop de séries ({len({r.get(series) for r in rows})}, au plus {limits['max_series']}) : réduire les groupes.")
    keys = [x] + ([series] if series else [])
    if _duplicates(rows, keys):
        raise PublishError(f"Plus d'une ligne par {' et '.join(keys)} : ajouter une série ou filtrer le tableau d'abord.")
    if chart == "line":
        if len({r.get(x) for r in rows}) < 2:
            raise PublishError("Une courbe demande au moins 2 semaines : utiliser des barres pour une seule période.")
        if x not in TIME_COLUMNS:
            raise PublishError(f"Une courbe demande un axe du temps, et '{x}' n'en est pas un : utiliser des barres.")


def build_publication(stored: dict, chart: str, x: str, y: str, series: str, title: str, note: str, limits: dict) -> dict:
    """stored: a result of this question, as tools.RESULTS keeps it (rows reloaded through the engine)."""
    rows: list[dict] = stored["rows"]
    if not rows:
        raise PublishError("Ce résultat n'a aucune ligne à montrer.")
    if len(rows) > limits["max_rows_shown"]:
        raise PublishError(f"{len(rows)} lignes, au plus {limits['max_rows_shown']} : réduire le tableau d'abord.")
    chart = (chart or "table").strip().lower()
    x, y, series = (x or "").strip(), (y or "").strip(), (series or "").strip()
    check_chart(rows, chart, x, y, series, limits)
    spec = None
    if chart != "table":
        spec = {"type": chart, "x": x, "y": y, "series": series or None, "x_time": x in TIME_COLUMNS, "y_time": y in TIME_COLUMNS}
    return {"result_id": stored["id"], "title": (title or stored["title"]).strip()[:160], "note": (note or "").strip()[:300],
            "caveats": list(stored.get("caveats", [])), "columns": columns_of(rows), "rows": rows, "row_count": len(rows), "chart": spec,
            "source": {"tool": stored["tool"], "args": stored["args"], "filters": stored.get("filters", {}), "file": stored["source"]["fichier"],
                       "sha256": stored["source"]["sha256"][:12], "synthetic": stored["source"]["synthetique"],
                       "provenance": stored.get("provenance") or {}}}


def default_publication(results: dict, limits: dict) -> dict | None:
    """When the model published nothing and made one table, show that table."""
    if len(results) != 1:
        return None
    stored = next(iter(results.values()))
    if not stored["rows"] or len(stored["rows"]) > limits["max_rows_shown"]:
        return None
    return build_publication(stored, "table", "", "", "", "", "", limits)
