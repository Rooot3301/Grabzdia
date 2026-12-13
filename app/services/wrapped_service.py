"""Statistiques du « Wrapped 2026 » calculées depuis l'historique.

Module pur (sans Qt) : reçoit la liste de dicts issue de
`DownloadJob.to_dict()` (plus récent d'abord) et renvoie des valeurs prêtes
à afficher.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, tzinfo
from typing import Any

from app.models.application_settings import ApplicationSettings
from app.models.download_job import DownloadStatus
from app.utils.url_host import infer_thumbnail_url, source_label

WRAPPED_YEAR = 2026
MAX_THUMBNAILS = 24
PERIOD_START = date(2026, 12, 1)
PERIOD_END = date(2027, 1, 31)

_MONTHS = (
    "janvier", "février", "mars", "avril", "mai", "juin",
    "juillet", "août", "septembre", "octobre", "novembre", "décembre",
)


@dataclass(frozen=True, slots=True)
class PlatformShare:
    name: str
    count: int
    percent: int


@dataclass(frozen=True, slots=True)
class WrappedStats:
    total: int
    first_date: date | None
    record_day: date | None
    record_day_count: int
    by_month: tuple[int, ...]
    top_month: int | None
    platforms: tuple[PlatformShare, ...]
    video_count: int
    audio_count: int
    section_count: int
    conversion_count: int
    thumbnails: tuple[str, ...]
    truncated: bool


def month_name(month: int) -> str:
    return _MONTHS[month - 1]


def format_day(day: date) -> str:
    number = "1er" if day.day == 1 else str(day.day)
    return f"{number} {month_name(day.month)}"


def counted_day(entry: dict[str, Any], tz: tzinfo | None = None) -> date | None:
    """Jour local de fin d'un téléchargement réellement fait, sinon None.

    Seuls comptent les COMPLETED qui ne sont pas des sauts d'archive
    (« Déjà téléchargé »). `tz` None = fuseau local de la machine. Règle
    partagée avec les compteurs annuels (`year_stats_service`).
    """
    if str(entry.get("status", "")) != DownloadStatus.COMPLETED.value:
        return None
    if entry.get("already_archived"):  # sauté par l'archive : rien de téléchargé
        return None
    try:
        timestamp = datetime.fromisoformat(str(entry.get("finished_at", ""))).astimezone(tz)
    except (TypeError, ValueError, OverflowError):
        return None
    return timestamp.date()


def _finished_day(entry: dict[str, Any], year: int) -> date | None:
    day = counted_day(entry)
    return day if day is not None and day.year == year else None


def _thumbnail_of(entry: dict[str, Any]) -> str:
    thumb = str(entry.get("thumbnail_url") or "")
    if thumb:
        return thumb
    return infer_thumbnail_url(str(entry.get("url") or ""))


def _positive_int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def is_section(entry: dict[str, Any]) -> bool:
    return _positive_int(entry.get("section_end")) > _positive_int(entry.get("section_start")) >= 0


def share_percent(count: int, total: int) -> int:
    """Part en %, honnête : jamais 0 % pour un vrai compte, 100 % seulement si c'est tout."""
    if count <= 0 or total <= 0:
        return 0
    if count >= total:
        return 100
    return max(1, min(99, round(100 * count / total)))


def compute_wrapped(
    entries: list[dict[str, Any]], history_limit: int, year: int = WRAPPED_YEAR
) -> WrappedStats:
    by_day: Counter[date] = Counter()
    by_month = [0] * 12
    platform_counts: Counter[str] = Counter()
    video_count = audio_count = section_count = conversion_count = 0
    thumbnails: list[str] = []
    seen_thumbs: set[str] = set()
    total = 0

    for entry in entries:
        day = _finished_day(entry, year)
        if day is None:
            continue
        total += 1
        by_day[day] += 1
        by_month[day.month - 1] += 1

        name = source_label(str(entry.get("url") or ""))
        if name:
            platform_counts[name] += 1

        mode = str(entry.get("mode", ""))
        if mode == "video":
            video_count += 1
        elif mode == "audio":
            audio_count += 1

        if is_section(entry):
            section_count += 1
        if entry.get("conversion"):
            conversion_count += 1

        if len(thumbnails) < MAX_THUMBNAILS:
            thumb = _thumbnail_of(entry)
            if thumb and thumb not in seen_thumbs:
                seen_thumbs.add(thumb)
                thumbnails.append(thumb)

    record_day: date | None = None
    record_count = 0
    for day, count in by_day.items():
        if count > record_count or (count == record_count and record_day and day > record_day):
            record_day, record_count = day, count

    top_month: int | None = None
    if total:
        best = max(by_month)
        # Égalité : le mois le plus récent l'emporte.
        top_month = max(i for i, c in enumerate(by_month) if c == best) + 1

    ranked = sorted(platform_counts.items(), key=lambda item: (-item[1], item[0]))[:3]
    platforms = tuple(
        PlatformShare(name=name, count=count, percent=share_percent(count, total))
        for name, count in ranked
    )

    return WrappedStats(
        total=total,
        first_date=min(by_day) if by_day else None,
        record_day=record_day,
        record_day_count=record_count,
        by_month=tuple(by_month),
        top_month=top_month,
        platforms=platforms,
        video_count=video_count,
        audio_count=audio_count,
        section_count=section_count,
        conversion_count=conversion_count,
        thumbnails=tuple(thumbnails),
        truncated=len(entries) >= history_limit,
    )


def in_wrapped_period(today: date) -> bool:
    return PERIOD_START <= today <= PERIOD_END


def is_evo_version(version: str) -> bool:
    return "-evo" in version


def already_seen(settings: ApplicationSettings, version: str) -> bool:
    if is_evo_version(version):
        return settings.wrapped_2026_seen_evo
    return settings.wrapped_2026_seen


def mark_seen(settings: ApplicationSettings, version: str) -> None:
    """Note le Wrapped comme vu pour ce canal. Ne sauvegarde pas."""
    if is_evo_version(version):
        settings.wrapped_2026_seen_evo = True
    else:
        settings.wrapped_2026_seen = True


def should_auto_show(
    stats: WrappedStats, settings: ApplicationSettings, today: date, version: str
) -> bool:
    return can_open(stats, today) and not already_seen(settings, version)


def can_open(stats: WrappedStats, today: date) -> bool:
    return in_wrapped_period(today) and stats.total >= 1
