"""Page Téléchargement : une analyse ne vaut que pour l'URL analysée."""

from __future__ import annotations

import pytest

from app.models.application_settings import ApplicationSettings
from app.models.media_info import MediaInfo

pytest.importorskip("pytestqt")

OLD = "https://example.com/old"
NEW = "https://example.com/new"


@pytest.fixture
def page(qtbot, tmp_path):
    from app.ui.pages import DownloadPage

    settings = ApplicationSettings()
    settings.default_download_directory = str(tmp_path)
    settings.last_download_directory = str(tmp_path)
    widget = DownloadPage(settings)
    qtbot.addWidget(widget)
    return widget


def _analysed(page, url: str = OLD) -> None:
    page.url.setText(url)
    page._emit_analyze()
    page.set_media(MediaInfo(media_id="old", title="Ancienne vidéo", original_url=url, duration=60))


def test_changing_the_url_invalidates_the_analysis(page):
    _analysed(page)
    assert page.download_button.isEnabled()

    page.url.setText(NEW)

    assert page.media is None
    assert not page.download_button.isEnabled() and not page.queue_button.isEnabled()
    assert page.media_title.text() == "Aucun média analysé"


def test_download_never_uses_the_previous_media(page):
    _analysed(page)
    jobs: list = []
    errors: list[str] = []
    page.job_ready.connect(lambda job, _start: jobs.append(job))
    page.error.connect(errors.append)

    page.url.setText(NEW)
    page._enqueue(True)

    assert jobs == []
    assert errors == ["Analysez d’abord une URL."]


def test_same_url_with_spaces_keeps_the_analysis(page):
    _analysed(page)
    page.url.setText(f"  {OLD} ")
    assert page.media is not None and page.download_button.isEnabled()


def test_result_for_a_url_edited_during_analysis_is_dropped(page):
    page.url.setText(OLD)
    page._emit_analyze()
    page.url.setText(NEW)  # l'utilisateur change d'avis pendant l'analyse
    page.set_media(MediaInfo(media_id="old", title="Ancienne vidéo", original_url=OLD))

    assert page.media is None
    assert not page.download_button.isEnabled()


# ---- Revue C2 : nouvelle analyse demandée pendant une analyse ----------------

def test_second_analyze_while_busy_never_pairs_the_old_result(page):
    requests: list[str] = []
    page.analyze_requested.connect(lambda url, _playlist: requests.append(url))
    page.url.setText(OLD)
    page._emit_analyze()
    page.set_busy(True)  # émis par MetadataService au lancement
    page.url.setText(NEW)
    page._emit_analyze()  # Entrée ou glisser-déposer : le service l'ignore

    page.set_busy(False)
    accepted = page.set_media(MediaInfo(media_id="old", title="Ancienne vidéo", original_url=OLD))

    assert requests == [OLD]
    assert accepted is False
    assert page.media is None
    assert not page.download_button.isEnabled()


def test_second_analyze_without_busy_signal_still_ignored(page):
    """Ordre exact de la revue, sans set_busy : la page ne doit pas compter sur lui."""
    page.url.setText(OLD)
    page._emit_analyze()
    page.url.setText(NEW)
    page._emit_analyze()

    assert page.set_media(MediaInfo(media_id="old", title="Ancienne vidéo", original_url=OLD)) is False
    assert page.media is None
    assert not page.download_button.isEnabled()


def test_analysis_can_be_requested_again_after_a_result(page):
    requests: list[str] = []
    page.analyze_requested.connect(lambda url, _playlist: requests.append(url))
    _analysed(page)
    page.url.setText(NEW)
    page._emit_analyze()
    assert requests == [OLD, NEW]


def test_rejected_url_does_not_lock_the_analysis(window, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    monkeypatch.setattr(QMessageBox, "warning", lambda *_args, **_kwargs: None)
    page = window.download_page
    page.url.setText("ftp://example.com/v")
    page._emit_analyze()  # refusée tout de suite par MetadataService, sans processus
    assert page._analyzing is False


# ---- Revue I1 : pas de miniature pour un résultat écarté ---------------------

def test_dropped_result_fetches_no_thumbnail(window, monkeypatch):
    fetched: list[str] = []
    monkeypatch.setattr(window, "_fetch_thumbnail", lambda media, *_args: fetched.append(media.media_id))
    page = window.download_page
    page.url.setText(OLD)
    page._requested_url = OLD  # analyse lancée pour OLD…
    page._analyzing = True
    page.url.setText(NEW)  # …puis l'utilisateur change l'URL
    generation = window._thumbnail_generation

    window._metadata_ready(MediaInfo(media_id="old", title="A", original_url=OLD, thumbnail_url="https://i/x.jpg"))

    assert fetched == []
    assert window._thumbnail_generation == generation
