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


# ---- Bug 2 : errorOccurred ne doit pas doubler l'état final -----------------

CRASH = QProcess.ExitStatus.CrashExit


def _running(instance) -> tuple[DownloadJob, QProcess]:
    job = _job()
    instance.enqueue(job)
    process = instance.runners[job.id].process
    assert job.status == DownloadStatus.RUNNING and process is not None
    return job, process


def test_cancel_records_a_single_cancelled_row(manager):
    instance, finished = manager
    job, process = _running(instance)

    instance.cancel(job.id)
    # Windows : terminate() est ignoré par yt-dlp, kill() suit → Crashed puis finished.
    process.errorOccurred.emit(QProcess.ProcessError.Crashed)
    process.finished.emit(1, CRASH)

    assert job.status == DownloadStatus.CANCELLED
    assert job.error == "Téléchargement annulé."
    assert finished == [job]
    assert instance.runners == {}


def test_crash_fails_once_with_the_diagnosis(manager):
    instance, finished = manager
    job, process = _running(instance)

    process.errorOccurred.emit(QProcess.ProcessError.Crashed)
    process.finished.emit(1, CRASH)

    assert job.status == DownloadStatus.FAILED
    assert finished == [job]
    assert instance.runners == {}


def test_failed_to_start_fails_once(manager):
    instance, finished = manager
    job, process = _running(instance)
    following = _job()
    instance.enqueue(following)

    process.errorOccurred.emit(QProcess.ProcessError.FailedToStart)

    assert job.status == DownloadStatus.FAILED
    assert job.error == "Impossible d’exécuter yt-dlp."
    assert job.finished_at
    assert finished == [job]
    assert list(instance.runners) == [following.id]


# ---- Bug 3 : vidéo sautée car déjà dans l'archive ----------------------------

NORMAL = QProcess.ExitStatus.NormalExit


class FakeOutput:
    """QProcess réduit à sa sortie : bytes consommables, comme dans les autres tests."""

    def __init__(self, out: bytes) -> None:
        self.out = out

    def readAllStandardOutput(self) -> bytes:  # noqa: N802 (API Qt)
        data, self.out = self.out, b""
        return data

    def deleteLater(self) -> None:  # noqa: N802 (API Qt)
        pass


def _run_with_output(job: DownloadJob, out: bytes, code: int = 0):
    from app.services.download_service import DownloadRunner

    job.status = DownloadStatus.RUNNING
    runner = DownloadRunner(job, binaries=FakeBinaries())
    events: dict[str, list] = {"finished": [], "failed": [], "output": []}
    runner.finished.connect(events["finished"].append)
    runner.failed.connect(lambda _id, message: events["failed"].append(message))
    runner.output.connect(events["output"].append)
    runner.process = FakeOutput(out)  # type: ignore[assignment]
    runner._read()
    runner._done(code, NORMAL)
    return runner, events


def test_archive_jobs_ask_ytdlp_to_report_skips():
    """--print rend yt-dlp silencieux (--quiet implicite) : sans --no-quiet, la
    ligne « already been recorded in the archive » n'est jamais écrite."""
    from app.services.download_service import DownloadRunner

    assert "--no-quiet" in DownloadRunner(_job(use_archive=True), binaries=None).arguments()
    assert "--no-quiet" not in DownloadRunner(_job(), binaries=None).arguments()


@pytest.mark.parametrize("line", [
    b"[download] jNQXAC9IVRw: has already been recorded in the archive\n",
    b"[download] Me at the zoo has already been recorded in the archive\n",
])
def test_archive_skip_is_reported_honestly(qtbot, line):
    job = _job(use_archive=True)
    _runner, events = _run_with_output(job, line)

    assert job.already_archived is True
    assert job.status == DownloadStatus.COMPLETED
    assert job.final_path == ""
    assert events["finished"] == [job.id] and events["failed"] == []
    # La ligne reste journalisée telle quelle.
    assert events["output"] == [line.decode().strip()]


def test_real_download_is_not_marked_archived(qtbot):
    job = _job(use_archive=True)
    _run_with_output(job, b"GZFILE:C:/v.mp4\n")
    assert job.already_archived is False


def test_archived_job_skips_conversion(qtbot, monkeypatch):
    def boom(*_args, **_kwargs):
        raise AssertionError("aucune conversion pour un média non téléchargé")

    monkeypatch.setattr("app.services.download_service.ConversionRunner", boom)
    job = _job(use_archive=True, conversion="edit")
    _runner, events = _run_with_output(job, b"[download] x: has already been recorded in the archive\n")

    assert job.already_archived and job.status == DownloadStatus.COMPLETED
    assert "Fichier téléchargé introuvable : conversion ignorée." not in events["output"]


def test_retry_clears_the_archived_flag(manager):
    instance, _finished = manager
    job = _job(already_archived=True, status=DownloadStatus.COMPLETED)
    instance.jobs.append(job)
    instance.retry(job.id)
    assert job.already_archived is False


def test_queue_item_shows_archived_without_file_actions(qtbot):
    from app.ui.download_item_widget import DownloadItemWidget

    job = _job(status=DownloadStatus.COMPLETED, already_archived=True, progress=100.0)
    item = DownloadItemWidget(job)
    qtbot.addWidget(item)

    assert item.status.text() == "Déjà téléchargé"
    assert "Déjà dans l’archive anti-doublons : rien n’a été retéléchargé. Pour le retélécharger, décochez « Éviter de télécharger deux fois le même média » dans Paramètres." in item.details.text()
    assert item.open.isHidden() and item.play.isHidden()


def test_history_and_dashboard_label_archived_entries():
    from app.ui.pages.dashboard_page import DashboardPage
    from app.ui.pages.history_page import HistoryPage

    entry = _job(status=DownloadStatus.COMPLETED, already_archived=True).to_dict()
    assert HistoryPage._status_text(entry) == "Déjà téléchargé"
    assert DashboardPage._status_pill(entry) == ("Déjà téléchargé", "completed")
    legacy = _job(status=DownloadStatus.COMPLETED).to_dict()
    del legacy["already_archived"]
    assert HistoryPage._status_text(legacy) == "Terminé"


def test_main_window_announces_an_archived_job(window, monkeypatch):
    notes: list[tuple[str, str, bool]] = []
    monkeypatch.setattr(window.notifications, "notify", lambda title, message, success=True: notes.append((title, message, success)))
    job = _job(title="Ma vidéo", status=DownloadStatus.COMPLETED, already_archived=True)

    window._job_finished(job)

    assert window.statusBar().currentMessage() == "Ma vidéo : Déjà téléchargé"
    assert notes == [("Déjà téléchargé", "Ma vidéo\nDéjà dans l’archive anti-doublons : rien n’a été retéléchargé. Pour le retélécharger, décochez « Éviter de télécharger deux fois le même média » dans Paramètres.", True)]


# ---- Bug 5 : annuler une tâche encore en attente -----------------------------

def test_queue_item_offers_cancel_while_waiting(qtbot):
    from app.ui.download_item_widget import DownloadItemWidget

    item = DownloadItemWidget(_job())
    qtbot.addWidget(item)
    assert not item.cancel.isHidden()


def test_cancelled_queued_job_never_starts(manager):
    instance, finished = manager
    running, _process = _running(instance)
    waiting = _job()
    instance.enqueue(waiting)

    instance.cancel(waiting.id)

    assert waiting.status == DownloadStatus.CANCELLED
    assert waiting.error == "Téléchargement annulé."
    assert waiting.finished_at
    assert finished == [waiting]
    # La place se libère : la tâche annulée ne doit pas être prise.
    instance.runners[running.id].finished.emit(running.id)
    assert instance.runners == {}
    assert waiting.status == DownloadStatus.CANCELLED


def test_cancel_ignores_a_finished_job(manager):
    instance, finished = manager
    done = _job(status=DownloadStatus.COMPLETED)
    instance.jobs.append(done)
    instance.cancel(done.id)
    assert done.status == DownloadStatus.COMPLETED and finished == []


def test_cancelled_queued_job_is_dropped_from_the_saved_queue(window):
    job = _job()
    window._on_job_ready(job, False)
    assert [entry["id"] for entry in window.queue_service.load()] == [job.id]

    window.download_page.items[job.id].cancel.click()

    assert job.status == DownloadStatus.CANCELLED
    assert window.queue_service.load() == []


# ---- Revue C1 / M4 : file entièrement en échec au lancement ------------------

def _track(instance) -> dict[str, list[str]]:
    """Ordre des signaux par tâche : « updated » / « finished »."""
    events: dict[str, list[str]] = {}
    instance.job_updated.connect(lambda job: events.setdefault(job.id, []).append("updated"))
    instance.job_finished.connect(lambda job: events.setdefault(job.id, []).append("finished"))
    return events


def _assert_drained_once(jobs: list[DownloadJob], events: dict[str, list[str]]) -> None:
    assert all(job.status == DownloadStatus.FAILED for job in jobs)
    for job in jobs:
        # Un seul état final, et aucune mise à jour périmée après lui.
        assert events[job.id].count("finished") == 1
        assert events[job.id][-1] == "finished"


def test_hundreds_of_start_failures_drain_without_recursion(qtbot):
    from app.services.binary_service import BinaryNotFoundError

    class NoBinaries:
        def locate(self, name: str) -> Path:
            raise BinaryNotFoundError(f"{name}.exe est introuvable.")

    instance = DownloadManager(binaries=NoBinaries(), maximum=2)
    jobs = [_job() for _ in range(400)]
    for job in jobs:
        instance.enqueue(job, start=False)
    events = _track(instance)

    instance.start_available()

    _assert_drained_once(jobs, events)
    assert instance.runners == {}


def test_synchronous_failed_to_start_drains_without_recursion(qtbot, monkeypatch):
    # Sous Windows, QProcess.start() émet errorOccurred(FailedToStart) avant de rendre la main.
    monkeypatch.setattr(QProcess, "start", lambda self: self.errorOccurred.emit(QProcess.ProcessError.FailedToStart))
    instance = DownloadManager(binaries=FakeBinaries(), maximum=2)
    jobs = [_job() for _ in range(400)]
    for job in jobs:
        instance.enqueue(job, start=False)
    events = _track(instance)

    instance.start_available()

    _assert_drained_once(jobs, events)
    assert all(job.error == "Impossible d’exécuter yt-dlp." for job in jobs)
    assert instance.runners == {}
