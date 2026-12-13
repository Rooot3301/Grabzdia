"""La fenêtre de mise à jour (vérification silencieuse du démarrage) attend que
les fenêtres de démarrage soient fermées au lieu de s'ouvrir par-dessus."""
from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication, QDialog

from app.ui import main_window as module
from app.ui.main_window import MainWindow

REAL_ONBOARDING = MainWindow._maybe_show_onboarding
RELEASES = [{"version": "9.9.9", "page": "", "notes": "", "asset": "", "prerelease": False}]


@pytest.fixture
def offered(monkeypatch) -> list[str]:
    calls: list[str] = []

    def fake_exec(self):
        calls.append(self.info["version"])
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(module.UpdateDialog, "exec", fake_exec)
    monkeypatch.setattr(module, "choose_update", lambda channel, current, releases: releases[0])
    return calls


def test_silent_update_waits_for_startup_dialogs(window, monkeypatch, offered) -> None:
    window._update_silent = True
    window._on_update_checked(RELEASES, "")
    assert offered == []
    monkeypatch.setattr(window, "_maybe_show_wrapped", lambda: False)
    monkeypatch.setattr(window, "_maybe_show_whats_new", lambda first_install, wrapped_shown: None)
    window.settings.onboarding_completed = True
    REAL_ONBOARDING(window)
    assert offered == ["9.9.9"]


def test_silent_update_waits_for_an_open_modal(window, qtbot, monkeypatch, offered) -> None:
    window._startup_dialogs_done = True
    modal: list[object] = [object()]
    monkeypatch.setattr(QApplication, "activeModalWidget", staticmethod(lambda: modal[0] if modal else None))
    window._update_silent = True
    window._on_update_checked(RELEASES, "")
    assert offered == []
    modal.clear()
    qtbot.waitUntil(lambda: offered == ["9.9.9"], timeout=3000)


def test_manual_check_opens_right_away(window, offered) -> None:
    window._update_silent = False
    window._on_update_checked(RELEASES, "")
    assert offered == ["9.9.9"]
