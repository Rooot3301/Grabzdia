from __future__ import annotations

from datetime import date
from typing import Any

from app.models.application_settings import ApplicationSettings
from app.services.wrapped_service import (
    MAX_THUMBNAILS,
    PERIOD_END,
    PERIOD_START,
    WrappedStats,
    already_seen,
    can_open,
    compute_wrapped,
    format_day,
    in_wrapped_period,
    is_evo_version,
    mark_seen,
    month_name,
    share_percent,
    should_auto_show,
)
from app.utils.url_host import infer_thumbnail_url, source_label


def _entry(
    finished_at: str,
    status: str = "completed",
    url: str = "https://www.youtube.com/watch?v=abc",
    mode: str = "video",
    **extra: Any,
) -> dict[str, Any]:
    return {"finished_at": finished_at, "status": status, "url": url, "mode": mode, **extra}


def _at(month: int, day: int, **kwargs: Any) -> dict[str, Any]:
    return _entry(f"2026-{month:02d}-{day:02d}T12:00:00+00:00", **kwargs)


def test_empty_history_gives_zero_stats() -> None:
    stats = compute_wrapped([], 500)
    assert stats.total == 0
    assert stats.first_date is None
    assert stats.top_month is None
    assert stats.platforms == ()
    assert stats.truncated is False


def test_only_completed_entries_of_the_year_count() -> None:
    entries = [
        _entry("2025-12-31T12:00:00+00:00"),
        _entry("2026-03-01T12:00:00+00:00"),
        _entry("2027-01-02T12:00:00+00:00"),
        _entry("2026-03-02T12:00:00+00:00", status="failed"),
        _entry("2026-03-03T12:00:00+00:00", status="cancelled"),
    ]
    assert compute_wrapped(entries, 500).total == 1


def test_archive_skips_are_not_counted() -> None:
    """« Déjà téléchargée » (archive anti-doublons) : rien n'a été téléchargé."""
    entries = [_at(3, 1), _at(3, 2, already_archived=True)]
    stats = compute_wrapped(entries, 500)
    assert stats.total == 1
    assert stats.record_day_count == 1


def test_invalid_or_missing_fields_are_ignored() -> None:
    no_url = _at(5, 1)
    del no_url["url"]
    entries = [
        _entry(""),
        _entry("pas une date"),
        no_url,
        _at(5, 2, mode="bizarre"),
        _at(5, 3),
    ]
    stats = compute_wrapped(entries, 500)
    assert stats.total == 3
    assert stats.video_count == 2
    assert stats.audio_count == 0
    assert source_label("") not in [p.name for p in stats.platforms]


def test_record_day_and_top_month_ties_take_most_recent() -> None:
    entries = [_at(9, 5), _at(9, 5), _at(8, 10), _at(8, 10)]
    stats = compute_wrapped(entries, 500)
    assert stats.record_day == date(2026, 9, 5)
    assert stats.record_day_count == 2
    assert stats.top_month == 9
    assert stats.by_month[7] == 2
    assert stats.by_month[8] == 2
    assert len(stats.by_month) == 12


def test_first_date_is_oldest_counted_day() -> None:
    entries = [_at(9, 5), _at(2, 14), _at(6, 1), _entry("2025-01-01T12:00:00+00:00")]
    assert compute_wrapped(entries, 500).first_date == date(2026, 2, 14)


def test_platforms_top_three_with_percent() -> None:
    entries = (
        [_at(3, 1) for _ in range(5)]
        + [_at(3, 2, url="https://www.twitch.tv/videos/1") for _ in range(3)]
        + [_at(3, 3, url="https://www.tiktok.com/@a/video/1")]
        + [_at(3, 4, url="https://vimeo.com/1")]
    )
    stats = compute_wrapped(entries, 500)
    assert tuple(p.name for p in stats.platforms) == ("YouTube", "Twitch", "TikTok")
    assert stats.platforms[0].percent == 50
    assert stats.platforms[0].count == 5


def test_video_audio_sections_conversions_counts() -> None:
    entries = [
        _at(4, 1, mode="video"),
        _at(4, 2, mode="audio"),
        _at(4, 3, mode="audio", section_start=10, section_end=20),
        _at(4, 4, mode="video", conversion="edit"),
        _at(4, 5, mode="video", section_start=0, section_end=0),
    ]
    stats = compute_wrapped(entries, 500)
    assert stats.video_count == 3
    assert stats.audio_count == 2
    assert stats.section_count == 1
    assert stats.conversion_count == 1


def test_thumbnails_dedup_limit_and_fallback() -> None:
    entries = [_at(6, 1, thumbnail_url="https://img/shared.jpg")]
    entries.append(_at(6, 2, thumbnail_url="https://img/shared.jpg"))
    entries += [_at(6, 3, thumbnail_url=f"https://img/{i}.jpg") for i in range(30)]
    stats = compute_wrapped(entries, 500)
    assert len(stats.thumbnails) == MAX_THUMBNAILS
    assert len(set(stats.thumbnails)) == len(stats.thumbnails)
    assert stats.thumbnails[0] == "https://img/shared.jpg"

    yt_url = "https://www.youtube.com/watch?v=abcdefghijk"
    fallback = compute_wrapped(
        [_at(6, 1, url=yt_url), _at(6, 2, url="https://example.com/x")], 500
    )
    assert fallback.thumbnails == (infer_thumbnail_url(yt_url),)


def test_truncated_when_history_reaches_limit() -> None:
    entries = [_at(1, 1) for _ in range(10)]
    assert compute_wrapped(entries, history_limit=10).truncated is True
    assert compute_wrapped(entries, history_limit=11).truncated is False


def test_month_name_and_format_day() -> None:
    assert month_name(7) == "juillet"
    assert month_name(12) == "décembre"
    assert format_day(date(2026, 7, 20)) == "20 juillet"
    assert format_day(date(2026, 12, 1)) == "1er décembre"


def _stats(total: int) -> WrappedStats:
    return compute_wrapped([_at(3, 1) for _ in range(total)], 500)


def test_period_bounds() -> None:
    assert (PERIOD_START.year, PERIOD_START.month, PERIOD_START.day) == (2026, 12, 1)
    assert (PERIOD_END.year, PERIOD_END.month, PERIOD_END.day) == (2027, 1, 31)
    assert in_wrapped_period(date(2026, 11, 30)) is False
    assert in_wrapped_period(date(2026, 12, 1)) is True
    assert in_wrapped_period(date(2027, 1, 31)) is True
    assert in_wrapped_period(date(2027, 2, 1)) is False


def test_is_evo_version() -> None:
    assert is_evo_version("1.3.0-evo.4") is True
    assert is_evo_version("1.3.0") is False


def test_evo_and_stable_flags_are_separate() -> None:
    s = ApplicationSettings()
    mark_seen(s, "1.3.0-evo.4")
    assert s.wrapped_2026_seen_evo is True
    assert s.wrapped_2026_seen is False
    assert already_seen(s, "1.3.0") is False
    assert already_seen(s, "1.3.0-evo.5") is True
    mark_seen(s, "1.3.0")
    assert s.wrapped_2026_seen is True


def test_should_auto_show() -> None:
    day = date(2026, 12, 13)
    version = "1.3.0"
    fresh = ApplicationSettings()
    assert should_auto_show(_stats(3), fresh, day, version) is True
    assert should_auto_show(_stats(3), fresh, date(2027, 2, 1), version) is False
    assert should_auto_show(_stats(3), fresh, date(2026, 11, 30), version) is False
    assert should_auto_show(_stats(0), fresh, day, version) is False
    seen = ApplicationSettings(wrapped_2026_seen=True)
    assert should_auto_show(_stats(3), seen, day, version) is False
    assert should_auto_show(_stats(3), seen, day, "1.3.0-evo.1") is True


def test_can_open() -> None:
    assert can_open(_stats(2), date(2026, 12, 13)) is True
    assert can_open(_stats(2), date(2027, 2, 1)) is False
    assert can_open(_stats(0), date(2026, 12, 13)) is False


def test_settings_roundtrip_keeps_wrapped_flags() -> None:
    restored = ApplicationSettings.from_dict(ApplicationSettings(wrapped_2026_seen=True).to_dict())
    assert restored.wrapped_2026_seen is True
    empty = ApplicationSettings.from_dict({})
    assert empty.wrapped_2026_seen is False
    assert empty.wrapped_2026_seen_evo is False


def test_share_percent_is_honest() -> None:
    assert share_percent(0, 400) == 0
    assert share_percent(1, 400) == 1
    assert share_percent(399, 400) == 99
    assert share_percent(400, 400) == 100
    assert share_percent(5, 10) == 50
    assert share_percent(0, 0) == 0


def test_platform_percent_never_rounds_to_extremes() -> None:
    entries = [_at(3, 1) for _ in range(399)] + [_at(3, 2, url="https://vimeo.com/1")]
    stats = compute_wrapped(entries, 500)
    assert [(p.name, p.percent) for p in stats.platforms] == [("YouTube", 99), ("Vimeo", 1)]
