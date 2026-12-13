"""Fenêtre « Quoi de neuf » : une fois par version, après l'accueil, jamais à
la première installation ni par-dessus le Wrapped."""
from __future__ import annotations

from datetime import date

import pytest
from PySide6.QtWidgets import QDialog, QLabel

from app.ui.main_window import MainWindow
from app.ui.onboarding_dialog import OnboardingDialog
from app.ui.whats_new_dialog import WhatsNewDialog
from app.ui.wrapped_dialog import WrappedDialog

REAL_ONBOARDING = MainWindow._maybe_show_onboarding
REAL_WRAPPED = MainWindow._maybe_show_wrapped
NOTES = "### Corrections\n- Une vidéo en attente peut être annulée."
OUT_OF_PERIOD = date(2026, 3, 1)


@pytest.fixture
def shown(monkeypatch) -> list[str]:
    calls: list[str] = []

    def recorder(name: str):
        def fake_exec(self):
            calls.append(name)
            return QDialog.DialogCode.Rejected
        return fake_exec

    monkeypatch.setattr(WhatsNewDialog, "exec", recorder("whats_new"))
    monkeypatch.setattr(WrappedDialog, "exec", recorder("wrapped"))
    monkeypatch.setattr(OnboardingDialog, "exec", recorder("onboarding"))
    return calls


def _setup(window, monkeypatch, *, onboarded=True, last_seen="1.2.3", history=True, notes=NOTES, today=OUT_OF_PERIOD):
    monkeypatch.setattr(MainWindow, "_maybe_show_wrapped", REAL_WRAPPED)
    monkeypatch.setattr("app.ui.main_window.__version__", "1.3.0")
    monkeypatch.setattr("app.ui.main_window.load_section", lambda version: notes)
    monkeypatch.setattr(window, "_today", lambda: today)
    window.settings.onboarding_completed = onboarded
    window.settings.last_seen_version = last_seen
    window.settings.wrapped_2026_seen = False
    window.history_service.clear()
    if history:
        window.history_service.add({"finished_at": "2026-06-01T12:00:00+00:00", "status": "completed",
                                    "url": "https://www.youtube.com/watch?v=abc", "mode": "video"})


def test_upgrade_shows_once_then_never_again(window, monkeypatch, shown) -> None:
    _setup(window, monkeypatch)
    REAL_ONBOARDING(window)
    assert shown == ["whats_new"]
    assert window.settings.last_seen_version == "1.3.0"
    REAL_ONBOARDING(window)
    assert shown == ["whats_new"]


def test_first_install_gets_onboarding_only(window, monkeypatch, shown) -> None:
    _setup(window, monkeypatch, onboarded=False, last_seen="", history=False)
    REAL_ONBOARDING(window)
    assert shown == ["onboarding"]
    assert window.settings.last_seen_version == "1.3.0"


def test_old_user_without_onboarding_gets_both(window, monkeypatch, shown) -> None:
    _setup(window, monkeypatch, onboarded=False, last_seen="", history=True)
    REAL_ONBOARDING(window)
    assert shown == ["onboarding", "whats_new"]


def test_wrapped_replaces_whats_new(window, monkeypatch, shown) -> None:
    _setup(window, monkeypatch, today=date(2026, 12, 20))
    REAL_ONBOARDING(window)
    assert shown == ["wrapped"]
    assert window.settings.last_seen_version == "1.3.0"


def test_no_notes_shows_nothing_but_marks_seen(window, monkeypatch, shown) -> None:
    _setup(window, monkeypatch, notes=None)
    REAL_ONBOARDING(window)
    assert shown == []
    assert window.settings.last_seen_version == "1.3.0"


def test_dialog_shows_version_and_notes(qtbot) -> None:
    dialog = WhatsNewDialog("1.3.0-evo.5", NOTES)
    qtbot.addWidget(dialog)
    titles = [label.text() for label in dialog.findChildren(QLabel)]
    assert any("Quoi de neuf dans Grabzdia 1.3.0 · beta evo.5" in text for text in titles)
    stable = WhatsNewDialog("1.3.0", NOTES)
    qtbot.addWidget(stable)
    assert any(label.text() == "Quoi de neuf dans Grabzdia 1.3.0" for label in stable.findChildren(QLabel))
    assert "Une vidéo en attente peut être annulée." in dialog.notes.toPlainText()
