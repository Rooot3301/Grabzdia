"""Suites de la relecture evo.5 : Relancer suit l'archive actuelle, une seule
erreur par analyse plantée, carte de file sans saut de hauteur."""
from __future__ import annotations

import pytest

pytest.importorskip("pytestqt")

from PySide6.QtCore import QProcess

from app.models.download_job import DownloadJob, DownloadStatus
from app.services.binary_service import BinaryService
from app.services.metadata_service import MetadataService


def test_redownload_uses_current_archive_setting(window, monkeypatch):
    """Après « décochez l'archive », Relancer doit vraiment retélécharger."""
    queued: list = []
    monkeypatch.setattr(window.manager, "enqueue", lambda job, start=True: queued.append(job))
    window.settings.use_download_archive = False
    window._redownload({"url": "https://example.com/v", "title": "v", "use_archive": True, "already_archived": True})
    assert queued[0].use_archive is False
    window.settings.use_download_archive = True
    window._redownload({"url": "https://example.com/v", "title": "v", "use_archive": False})
    assert queued[1].use_archive is True


def test_analysis_crash_reports_once(qtbot):
    """Crashed est toujours suivi de finished : seul FailedToStart échoue ici."""
    service = MetadataService(BinaryService())
    errors: list[str] = []
    service.failed.connect(errors.append)
    service._process_error(QProcess.ProcessError.Crashed)
    assert errors == []
    service._process_error(QProcess.ProcessError.FailedToStart)
    assert errors == ["Impossible d’exécuter yt-dlp."]


def test_running_card_details_do_not_wrap(qtbot):
    """Pendant le téléchargement, la ligne de détails change à chaque tick :
    elle ne passe à la ligne que pour une note (erreur, archive)."""
    from app.ui.download_item_widget import DownloadItemWidget

    job = DownloadJob(url="https://example.com/v", title="v", mode="video", quality="best", output_format="mp4", destination=".", filename_template="%(title)s.%(ext)s")
    job.status = DownloadStatus.RUNNING
    item = DownloadItemWidget(job)
    qtbot.addWidget(item)
    item.update_job(job)
    assert not item.details.wordWrap()
    job.status = DownloadStatus.COMPLETED
    job.already_archived = True
    item.update_job(job)
    assert item.details.wordWrap()
