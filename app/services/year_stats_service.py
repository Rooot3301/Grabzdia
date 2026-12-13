"""Compteurs annuels persistants, jamais tronqués.

L'historique est plafonné (`history_limit`) : un gros utilisateur perd ses
premiers mois et le Wrapped ne voit pas l'année entière. Ce fichier-ci ne
fait que grandir, un enregistrement par année, alimenté à chaque tâche
terminée. Capture invisible : rien ne l'affiche encore (futur Wrapped 2027).

Les règles de comptage sont celles de `wrapped_service` (mêmes helpers) :
seuls les COMPLETED hors « Déjà téléchargé » comptent, une playlist = 1,
jour et année en heure locale.

Robustesse : écriture atomique ; un fichier absent repart de zéro, un
fichier illisible est mis de côté (`.corrupt`) puis reconstruit. Aucune
erreur ne remonte dans le flux de téléchargement : elles sont journalisées.
"""
from __future__ import annotations

import contextlib
import json
import logging
import os
from datetime import tzinfo
from pathlib import Path
from typing import Any

from app.services.wrapped_service import counted_day, is_section
from app.utils.atomic_json import write_json_atomic
from app.utils.paths import year_stats_path
from app.utils.url_host import source_label

logger = logging.getLogger(__name__)

SCHEMA_VERSION = 1
_COUNTERS = ("total", "video", "audio", "sections", "conversions")


def empty_year() -> dict[str, Any]:
    return {
        "total": 0,
        "by_day": {},
        "by_month": [0] * 12,
        "platforms": {},
        "video": 0,
        "audio": 0,
        "sections": 0,
        "conversions": 0,
        "first_recorded_at": "",
    }


def _count(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 0


def _count_map(value: Any) -> dict[str, int]:
    if not isinstance(value, dict):
        return {}
    return {str(key): _count(count) for key, count in value.items() if _count(count) > 0}


def _normalized_year(value: Any) -> dict[str, Any]:
    """Répare un enregistrement abîmé sans perdre ce qui reste lisible."""
    year = empty_year()
    if not isinstance(value, dict):
        return year
    for key in _COUNTERS:
        year[key] = _count(value.get(key))
    year["by_day"] = _count_map(value.get("by_day"))
    year["platforms"] = _count_map(value.get("platforms"))
    months = value.get("by_month")
    if isinstance(months, list) and len(months) == 12:
        year["by_month"] = [_count(count) for count in months]
    first = value.get("first_recorded_at")
    year["first_recorded_at"] = first if isinstance(first, str) else ""
    return year


def record_entry(data: dict[str, Any], entry: dict[str, Any], tz: tzinfo | None = None) -> int | None:
    """Ajoute `entry` (un `DownloadJob.to_dict()`) aux compteurs de `data`.

    Modifie `data` en place et renvoie l'année comptée, ou None si l'entrée
    ne compte pas (échec, annulation, saut d'archive, date illisible) — dans
    ce cas `data` n'est pas touché.
    """
    day = counted_day(entry, tz)
    if day is None:
        return None
    years = data.get("years")
    if not isinstance(years, dict):
        years = data["years"] = {}
    key = str(day.year)
    year = years[key] = _normalized_year(years.get(key))

    year["total"] += 1
    iso_day = day.isoformat()
    year["by_day"][iso_day] = year["by_day"].get(iso_day, 0) + 1
    year["by_month"][day.month - 1] += 1
    if not year["first_recorded_at"] or iso_day < year["first_recorded_at"]:
        year["first_recorded_at"] = iso_day

    platform = source_label(str(entry.get("url") or ""))
    if platform:
        year["platforms"][platform] = year["platforms"].get(platform, 0) + 1

    mode = str(entry.get("mode", ""))
    if mode == "video":
        year["video"] += 1
    elif mode == "audio":
        year["audio"] += 1
    if is_section(entry):
        year["sections"] += 1
    if entry.get("conversion"):
        year["conversions"] += 1
    data["version"] = SCHEMA_VERSION
    return day.year


class YearStatsService:
    def __init__(self, path: Path | None = None, tz: tzinfo | None = None) -> None:
        self.path = path if path is not None else year_stats_path()
        self.tz = tz

    def load(self) -> dict[str, Any]:
        try:
            return self._read()
        except OSError:
            logger.warning("Lecture des statistiques annuelles impossible : %s", self.path, exc_info=True)
            return {}

    def _read(self) -> dict[str, Any]:
        """Comme `load`, mais une erreur de lecture (fichier verrouillé…) remonte :
        `record` ne doit pas réécrire l'année à partir de zéro dans ce cas."""
        try:
            raw = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return {}
        try:
            value = json.loads(raw)
        except ValueError:
            value = None
        if isinstance(value, dict):
            return value
        self._set_aside_corrupt()
        return {}

    def _set_aside_corrupt(self) -> None:
        backup = self.path.with_name(self.path.name + ".corrupt")
        logger.warning("Statistiques annuelles illisibles, reconstruites (copie : %s)", backup)
        with contextlib.suppress(OSError):
            os.replace(self.path, backup)

    def year(self, year: int) -> dict[str, Any]:
        years = self.load().get("years")
        return _normalized_year(years.get(str(year)) if isinstance(years, dict) else None)

    def record(self, entry: dict[str, Any]) -> None:
        """Compte une tâche terminée. Ne lève jamais : journalise et continue."""
        try:
            if not isinstance(entry, dict) or counted_day(entry, self.tz) is None:
                return
            data = self._read()
            if record_entry(data, entry, self.tz) is not None:
                write_json_atomic(self.path, data)
        except Exception:
            logger.exception("Mise à jour des statistiques annuelles impossible")
