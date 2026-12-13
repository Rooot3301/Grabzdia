"""Compteurs annuels persistants (capture invisible pour le futur Wrapped 2027).

Le fichier ne fait que grandir : contrairement à l'historique (plafonné par
`history_limit`), il garde l'année complète.
"""
from __future__ import annotations

import json
from datetime import timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from app.models.download_job import DownloadJob, DownloadStatus
from app.services.year_stats_service import (
    SCHEMA_VERSION,
    YearStatsService,
    empty_year,
    record_entry,
)
from app.utils.paths import year_stats_path

PARIS_WINTER = timezone(timedelta(hours=1))


def _entry(
    finished_at: str = "2027-03-10T12:00:00+00:00",
    status: str = "completed",
    url: str = "https://www.youtube.com/watch?v=abc",
    mode: str = "video",
    **extra: Any,
) -> dict[str, Any]:
    return {"finished_at": finished_at, "status": status, "url": url, "mode": mode, **extra}


@pytest.fixture
def service(tmp_path: Path) -> YearStatsService:
    return YearStatsService(tmp_path / "year_stats.json", tz=PARIS_WINTER)


# ---- règles de comptage (fonction pure) ------------------------------------

def test_completed_entry_fills_every_counter() -> None:
    data: dict[str, Any] = {}
    assert record_entry(data, _entry(), tz=PARIS_WINTER) == 2027
    year = data["years"]["2027"]
    assert year["total"] == 1
    assert year["by_day"] == {"2027-03-10": 1}
    assert year["by_month"] == [0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0]
    assert year["platforms"] == {"YouTube": 1}
    assert (year["video"], year["audio"], year["sections"], year["conversions"]) == (1, 0, 0, 0)
    assert year["first_recorded_at"] == "2027-03-10"


def test_audio_section_conversion_and_platform_labels() -> None:
    data: dict[str, Any] = {}
    record_entry(data, _entry(mode="audio", url="https://soundcloud.com/a/b"), tz=PARIS_WINTER)
    record_entry(data, _entry(section_start=10, section_end=40), tz=PARIS_WINTER)
    record_entry(data, _entry(conversion="premiere"), tz=PARIS_WINTER)
    record_entry(data, _entry(url="https://www.example.com/x", section_start=5, section_end=5), tz=PARIS_WINTER)
    year = data["years"]["2027"]
    assert year["total"] == 4
    assert year["by_day"] == {"2027-03-10": 4}
    assert (year["video"], year["audio"], year["sections"], year["conversions"]) == (3, 1, 1, 1)
    assert year["platforms"] == {"SoundCloud": 1, "YouTube": 2, "Example": 1}


@pytest.mark.parametrize(
    "entry",
    [
        _entry(already_archived=True),  # « Déjà téléchargé » : rien n'a été téléchargé
        _entry(status="cancelled"),
        _entry(status="failed"),
        _entry(status="running"),
        _entry(finished_at=""),
        _entry(finished_at="pas une date"),
    ],
)
def test_non_counted_entries_leave_the_store_untouched(entry: dict[str, Any]) -> None:
    data: dict[str, Any] = {}
    assert record_entry(data, entry, tz=PARIS_WINTER) is None
    assert data == {}


def test_year_boundary_uses_local_time() -> None:
    data: dict[str, Any] = {}
    # 23 h 30 UTC le 31/12 = 00 h 30 le 1er janvier à Paris : compte pour 2027.
    assert record_entry(data, _entry("2026-12-31T23:30:00+00:00"), tz=PARIS_WINTER) == 2027
    # 22 h 30 UTC le 31/12 = 23 h 30 à Paris : reste en 2026.
    assert record_entry(data, _entry("2026-12-31T22:30:00+00:00"), tz=PARIS_WINTER) == 2026
    assert data["years"]["2027"]["by_day"] == {"2027-01-01": 1}
    assert data["years"]["2027"]["by_month"][0] == 1
    assert data["years"]["2026"]["by_day"] == {"2026-12-31": 1}
    assert data["years"]["2026"]["by_month"][11] == 1


def test_first_recorded_at_keeps_the_earliest_day() -> None:
    data: dict[str, Any] = {}
    record_entry(data, _entry("2027-05-02T12:00:00+00:00"), tz=PARIS_WINTER)
    record_entry(data, _entry("2027-01-03T12:00:00+00:00"), tz=PARIS_WINTER)
    assert data["years"]["2027"]["first_recorded_at"] == "2027-01-03"


def test_malformed_year_record_is_repaired_not_crashed() -> None:
    data: dict[str, Any] = {"years": {"2027": {"total": "x", "by_month": [1], "platforms": [], "by_day": None}}}
    assert record_entry(data, _entry(), tz=PARIS_WINTER) == 2027
    year = data["years"]["2027"]
    assert year["total"] == 1
    assert len(year["by_month"]) == 12 and sum(year["by_month"]) == 1
    assert year["platforms"] == {"YouTube": 1}


def test_empty_year_shape() -> None:
    year = empty_year()
    assert year["total"] == 0 and year["by_month"] == [0] * 12 and year["by_day"] == {}


# ---- service persistant -----------------------------------------------------

def test_service_persists_and_never_truncates(service: YearStatsService) -> None:
    for day in range(1, 4):
        for _ in range(167):  # 501 > history_limit par défaut (500)
            service.record(_entry(f"2027-02-{day:02d}T12:00:00+00:00"))
    reloaded = YearStatsService(service.path, tz=PARIS_WINTER).year(2027)
    assert reloaded["total"] == 501
    assert reloaded["by_day"] == {"2027-02-01": 167, "2027-02-02": 167, "2027-02-03": 167}
    stored = json.loads(service.path.read_text(encoding="utf-8"))
    assert stored["version"] == SCHEMA_VERSION


def test_skipped_entries_do_not_write_a_file(service: YearStatsService) -> None:
    service.record(_entry(status="failed"))
    service.record(_entry(already_archived=True))
    assert not service.path.exists()
    assert service.year(2027) == empty_year()


def test_corrupt_file_is_kept_aside_and_rebuilt(service: YearStatsService) -> None:
    service.path.write_text("{pas du json", encoding="utf-8")
    service.record(_entry())
    assert service.year(2027)["total"] == 1
    backup = service.path.with_name(service.path.name + ".corrupt")
    assert backup.read_text(encoding="utf-8") == "{pas du json"


def test_wrong_top_level_type_is_rebuilt(service: YearStatsService) -> None:
    service.path.write_text("[1, 2, 3]", encoding="utf-8")
    service.record(_entry())
    assert service.year(2027)["total"] == 1


def test_write_failure_is_logged_never_raised(
    service: YearStatsService, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def boom(*_args: Any, **_kwargs: Any) -> None:
        raise OSError("disque plein")

    monkeypatch.setattr("app.services.year_stats_service.write_json_atomic", boom)
    service.record(_entry())  # ne lève pas
    assert "statistiques annuelles" in caplog.text


def test_unexpected_entry_shape_never_raises(service: YearStatsService) -> None:
    service.record(None)  # type: ignore[arg-type]
    service.record({"status": "completed", "finished_at": 12})
    assert not service.path.exists()


def test_default_path_lives_in_appdata() -> None:
    assert YearStatsService().path == year_stats_path()
    assert year_stats_path().name == "year_stats.json"


# ---- intégration : chemin « tâche terminée » de la fenêtre ----------------

def _job(**overrides: Any) -> DownloadJob:
    base: dict[str, Any] = {
        "url": "https://www.youtube.com/watch?v=abc", "title": "t", "mode": "video", "quality": "1080p",
        "output_format": "mp4", "destination": ".", "filename_template": "%(title)s.%(ext)s",
        "finished_at": "2027-06-15T12:00:00+00:00",
    }
    base.update(overrides)
    return DownloadJob(**base)


def test_window_job_finished_feeds_the_year_store(window, tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(window.notifications, "notify", lambda *a, **k: None)
    window.year_stats_service = YearStatsService(tmp_path / "ys.json", tz=PARIS_WINTER)

    window._job_finished(_job(status=DownloadStatus.COMPLETED))
    window._job_finished(_job(status=DownloadStatus.COMPLETED, already_archived=True))
    window._job_finished(_job(status=DownloadStatus.CANCELLED))
    window._job_finished(_job(status=DownloadStatus.FAILED))

    year = window.year_stats_service.year(2027)
    assert year["total"] == 1
    assert year["by_month"][5] == 1


def test_window_job_finished_survives_a_broken_store(window, monkeypatch) -> None:
    monkeypatch.setattr(window.notifications, "notify", lambda *a, **k: None)

    def boom(_entry: Any) -> None:
        raise RuntimeError("inattendu")

    monkeypatch.setattr(window.year_stats_service, "record", boom)
    window._job_finished(_job(status=DownloadStatus.COMPLETED, title="survit"))
    assert window.history_service.load()[0]["title"] == "survit"


def test_transient_read_error_never_overwrites_the_year(
    service: YearStatsService, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fichier verrouillé un instant (antivirus) : on saute ce comptage plutôt
    que de réécrire l'année à partir de zéro."""
    service.record(_entry())
    service.record(_entry())
    before = service.path.read_text(encoding="utf-8")
    real_read = Path.read_text

    def locked(self: Path, *args: Any, **kwargs: Any) -> str:
        if self == service.path:
            raise PermissionError("fichier verrouillé")
        return real_read(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", locked)
    service.record(_entry())
    monkeypatch.setattr(Path, "read_text", real_read)
    assert service.path.read_text(encoding="utf-8") == before
    assert service.year(2027)["total"] == 2
