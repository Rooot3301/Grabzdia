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
