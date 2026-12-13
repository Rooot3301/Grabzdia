from __future__ import annotations

from datetime import date

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog

from app.services.settings_service import SettingsService
from app.ui.main_window import MainWindow
from app.ui.onboarding_dialog import OnboardingDialog
from app.ui.pages.dashboard_page import DashboardPage
from app.ui.wrapped_dialog import WrappedDialog

# La fixture `window` remplace ces méthodes sur la classe : on garde les vraies.
REAL_WRAPPED = MainWindow._maybe_show_wrapped
REAL_ONBOARDING = MainWindow._maybe_show_onboarding

IN_PERIOD = date(2026, 12, 20)


def _entry(url: str = "https://www.youtube.com/watch?v=abc") -> dict:
    return {
        "finished_at": "2026-06-01T12:00:00+00:00",
        "status": "completed",
        "url": url,
        "mode": "video",
    }


@pytest.fixture
def shown(monkeypatch) -> list[str]:
    calls: list[str] = []

    def fake_wrapped_exec(self):
        calls.append("wrapped")
        return QDialog.DialogCode.Rejected

    def fake_onboarding_exec(self):
        calls.append("onboarding")
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(WrappedDialog, "exec", fake_wrapped_exec)
    monkeypatch.setattr(OnboardingDialog, "exec", fake_onboarding_exec)
    return calls


def _setup(window, monkeypatch, today=IN_PERIOD, version="1.3.0", entries=True):
    monkeypatch.setattr(window, "_today", lambda: today)
    monkeypatch.setattr("app.ui.main_window.__version__", version)
    window.settings.wrapped_2026_seen = False
    window.settings.wrapped_2026_seen_evo = False
    window.history_service.clear()
    if entries:
        window.history_service.add(_entry())


def test_auto_show_opens_once_and_marks_seen(window, monkeypatch, shown) -> None:
    _setup(window, monkeypatch)
    REAL_WRAPPED(window)
    assert shown == ["wrapped"]
    assert window.settings.wrapped_2026_seen is True
    REAL_WRAPPED(window)
    assert shown == ["wrapped"]


def test_closing_early_still_marks_seen(window, monkeypatch, shown) -> None:
    _setup(window, monkeypatch)
    REAL_WRAPPED(window)
    assert SettingsService().load().wrapped_2026_seen is True


def test_no_auto_show_without_history_or_after_period(window, monkeypatch, shown) -> None:
    _setup(window, monkeypatch, entries=False)
    REAL_WRAPPED(window)
    assert shown == []
    _setup(window, monkeypatch, today=date(2027, 2, 1))
    REAL_WRAPPED(window)
    assert shown == []


def test_onboarding_then_wrapped(window, monkeypatch, shown) -> None:
    _setup(window, monkeypatch)
    window.settings.onboarding_completed = False
    # La fixture neutralise _maybe_show_wrapped sur la classe : on rétablit le vrai.
    monkeypatch.setattr(MainWindow, "_maybe_show_wrapped", REAL_WRAPPED)
    REAL_ONBOARDING(window)
    assert shown == ["onboarding", "wrapped"]


def test_evo_build_marks_only_evo_flag(window, monkeypatch, shown) -> None:
    _setup(window, monkeypatch, version="1.3.0-evo.4")
    REAL_WRAPPED(window)
    assert window.settings.wrapped_2026_seen_evo is True
    assert window.settings.wrapped_2026_seen is False


def test_dashboard_card_visible_in_period_and_opens(window, qtbot) -> None:
    window.history_service.clear()
    window.history_service.add(_entry())
    page = DashboardPage(window.history_service, window.settings, today=lambda: IN_PERIOD)
    qtbot.addWidget(page)
    page.show()
    assert page.wrapped_card.isVisibleTo(page)
    with qtbot.waitSignal(page.wrapped_requested, timeout=1000):
        qtbot.mouseClick(page.wrapped_card, Qt.MouseButton.LeftButton)


def test_dashboard_card_hidden_after_period(window, qtbot) -> None:
    window.history_service.clear()
    window.history_service.add(_entry())
    page = DashboardPage(window.history_service, window.settings, today=lambda: date(2027, 2, 1))
    qtbot.addWidget(page)
    page.show()
    assert not page.wrapped_card.isVisibleTo(page)


def test_wrapped_failure_never_blocks_startup(window, monkeypatch, shown) -> None:
    _setup(window, monkeypatch)

    def boom(*_a, **_k):
        raise RuntimeError("boom")

    monkeypatch.setattr("app.ui.main_window.compute_wrapped", boom)
    REAL_WRAPPED(window)
    assert shown == []


def test_home_card_click_opens_dialog_once(window, monkeypatch, shown, qtbot) -> None:
    _setup(window, monkeypatch)
    window.dashboard_page._today = lambda: IN_PERIOD
    window.dashboard_page.refresh()
    window.dashboard_page.show()
    assert window.dashboard_page.wrapped_card.isVisibleTo(window.dashboard_page)
    qtbot.mouseClick(window.dashboard_page.wrapped_card, Qt.MouseButton.LeftButton)
    assert shown == ["wrapped"]


def test_card_skips_compute_outside_period(window, monkeypatch, qtbot) -> None:
    calls: list[int] = []
    monkeypatch.setattr(
        "app.ui.pages.dashboard_page.compute_wrapped", lambda *a, **k: calls.append(1)
    )
    page = DashboardPage(window.history_service, window.settings, today=lambda: date(2027, 2, 1))
    qtbot.addWidget(page)
    page.refresh()
    assert calls == []
    assert page.wrapped_card.objectName() == "wrappedHomeCard"
