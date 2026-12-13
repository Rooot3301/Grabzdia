"""File d'attente et cycle de vie des tâches : un seul état final par tâche."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QProcess

from app.models.download_job import DownloadJob, DownloadStatus
from app.services.download_service import DownloadManager

pytest.importorskip("pytestqt")


def _job(**overrides) -> DownloadJob:
    base = {
        "url": "https://example.com/v", "title": "t", "mode": "video", "quality": "1080p",
        "output_format": "mp4", "destination": ".", "filename_template": "%(title)s.%(ext)s",
    }
    base.update(overrides)
    return DownloadJob(**base)


class FakeBinaries:
    def locate(self, name: str) -> Path:
        return Path(f"{name}.exe")


@pytest.fixture
def manager(qtbot, monkeypatch):
    """Manager dont les QProcess ne lancent jamais rien ; `finished` liste les
    tâches terminées dans l'ordre (= les lignes écrites dans l'historique)."""
    monkeypatch.setattr(QProcess, "start", lambda self: None)
    instance = DownloadManager(binaries=FakeBinaries(), maximum=1)
    finished: list[DownloadJob] = []
    instance.job_finished.connect(finished.append)
    return instance, finished


# ---- Bug 1 : échec au démarrage ----------------------------------------------

def test_start_failure_fails_the_job_once_and_moves_on(manager):
    instance, finished = manager
    broken = _job(url="ftp://example.com/v")
    healthy = _job()

    instance.enqueue(broken, start=False)
    instance.enqueue(healthy, start=False)
    instance.start_available()

    assert broken.status == DownloadStatus.FAILED
    assert broken.error == "Seules les URL HTTP et HTTPS valides sont acceptées."
    assert broken.finished_at
    assert finished == [broken]
    assert healthy.status == DownloadStatus.RUNNING
    assert list(instance.runners) == [healthy.id]


def test_missing_binary_fails_with_a_french_message(qtbot, monkeypatch):
    from app.services.binary_service import BinaryNotFoundError

    class NoBinaries:
        def locate(self, name: str) -> Path:
            raise BinaryNotFoundError(f"{name}.exe est introuvable.")

    instance = DownloadManager(binaries=NoBinaries(), maximum=1)
    finished: list[DownloadJob] = []
    instance.job_finished.connect(finished.append)
    job = _job()

    instance.enqueue(job)

    assert job.status == DownloadStatus.FAILED
    assert job.error == "yt-dlp.exe est introuvable."
    assert finished == [job]
    assert instance.runners == {}
