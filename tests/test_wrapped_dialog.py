from __future__ import annotations

import dataclasses
from datetime import date
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QLabel

from app.services.wrapped_service import PlatformShare, WrappedStats
from app.ui.wrapped_dialog import WrappedDialog

ALL_KEYS = ["welcome", "total", "month", "platform", "mode", "new", "wall", "outro"]


def _stats(**overrides: Any) -> WrappedStats:
    by_month = [0] * 12
    by_month[9], by_month[10], by_month[11] = 10, 20, 12
    base = WrappedStats(
        total=42,
        first_date=date(2026, 10, 3),
        record_day=date(2026, 11, 14),
        record_day_count=7,
        by_month=tuple(by_month),
        top_month=11,
        platforms=(
            PlatformShare(name="YouTube", count=30, percent=71),
            PlatformShare(name="TikTok", count=12, percent=29),
        ),
        video_count=35,
        audio_count=7,
        section_count=0,
        conversion_count=0,
        thumbnails=tuple(f"http://127.0.0.1:9/x{i}.jpg" for i in range(6)),
        truncated=False,
    )
    return dataclasses.replace(base, **overrides)


def _dialog(qtbot, stats: WrappedStats | None = None, name: str = "Romain") -> WrappedDialog:
    dialog = WrappedDialog(stats or _stats(), name)
    qtbot.addWidget(dialog)
    return dialog


def _texts(widget) -> list[str]:
    return [label.text() for label in widget.findChildren(QLabel)]


def test_all_screens_present_with_rich_stats(qtbot) -> None:
    assert _dialog(qtbot).screen_keys() == ALL_KEYS


def test_thin_stats_skip_month_and_wall_but_keep_new(qtbot) -> None:
    by_month = [0] * 12
    by_month[11] = 5
    stats = _stats(
        total=5,
        first_date=date(2026, 12, 1),
        by_month=tuple(by_month),
        top_month=12,
        thumbnails=("http://127.0.0.1:9/a.jpg", "http://127.0.0.1:9/b.jpg"),
    )
    keys = _dialog(qtbot, stats).screen_keys()
    assert "month" not in keys
    assert "wall" not in keys
    assert "new" in keys


def test_keyboard_navigation(qtbot) -> None:
    dialog = _dialog(qtbot)
    qtbot.keyClick(dialog, Qt.Key.Key_Right)
    assert dialog.current_index() == 1
    qtbot.keyClick(dialog, Qt.Key.Key_Left)
    assert dialog.current_index() == 0
    qtbot.keyClick(dialog, Qt.Key.Key_Left)
    assert dialog.current_index() == 0
    last = len(dialog.screen_keys()) - 1
    for _ in range(last + 3):
        qtbot.keyClick(dialog, Qt.Key.Key_Right)
    assert dialog.current_index() == last


def test_escape_closes(qtbot) -> None:
    dialog = _dialog(qtbot)
    dialog.show()
    qtbot.waitExposed(dialog)
    qtbot.keyClick(dialog, Qt.Key.Key_Escape)
    assert dialog.result() == QDialog.DialogCode.Rejected
    assert not dialog.isVisible()


def test_welcome_without_name(qtbot) -> None:
    dialog = _dialog(qtbot, name="  ")
    assert "Salut 👋" in _texts(dialog.screen_widget("welcome"))


def test_truncated_mention(qtbot) -> None:
    dialog = _dialog(qtbot, _stats(truncated=True, total=500))
    assert any("Sur tes 500 derniers téléchargements" in t for t in _texts(dialog))


def test_record_of_one_is_not_shown(qtbot) -> None:
    dialog = _dialog(qtbot, _stats(record_day_count=1))
    assert not any("Ton record" in t for t in _texts(dialog.screen_widget("total")))
    dialog = _dialog(qtbot, _stats(record_day_count=2))
    assert any("Ton record : 2 le 14 novembre" in t for t in _texts(dialog.screen_widget("total")))


def test_new_screen_mentions_own_usage(qtbot) -> None:
    dialog = _dialog(qtbot, _stats(section_count=3, conversion_count=0))
    usage = [t for t in _texts(dialog.screen_widget("new")) if "Tu as déjà fait" in t]
    assert len(usage) == 1
    assert "3 extraits" in usage[0]
    assert "conversion" not in usage[0]


def test_outro_texts(qtbot) -> None:
    texts = _texts(_dialog(qtbot).screen_widget("outro"))
    assert "Grabzdia a dépassé les 100 téléchargements." in texts
    assert "Rendez-vous en 2027." in texts
    assert "🦀" in texts


def test_logo_on_welcome_and_outro(qtbot) -> None:
    dialog = _dialog(qtbot)
    for key in ("welcome", "outro"):
        labels = dialog.screen_widget(key).findChildren(QLabel)
        assert any(
            label.pixmap() is not None and not label.pixmap().isNull() for label in labels
        ), key


def test_unreachable_thumbnails_do_not_crash(qtbot) -> None:
    dialog = _dialog(qtbot)
    dialog.show()
    while dialog.screen_keys()[dialog.current_index()] != "wall":
        dialog.next_screen()
    qtbot.wait(500)
    dialog.reject()
    qtbot.wait(200)


def test_mode_screen_skipped_without_video_or_audio(qtbot) -> None:
    keys = _dialog(qtbot, _stats(video_count=0, audio_count=0)).screen_keys()
    assert "mode" not in keys
    assert "new" in keys


def test_missing_logo_shows_nothing(qtbot, monkeypatch, tmp_path) -> None:
    import app.ui.wrapped_dialog as module

    monkeypatch.setattr(module, "wrapped_logo_path", lambda: tmp_path / "absent.png")
    dialog = _dialog(qtbot)
    for key in ("welcome", "outro"):
        labels = dialog.screen_widget(key).findChildren(QLabel)
        assert not any(
            label.pixmap() is not None and not label.pixmap().isNull() for label in labels
        ), key


def test_platform_percentages_honest(qtbot) -> None:
    stats = _stats(
        total=400,
        platforms=(
            PlatformShare(name="YouTube", count=399, percent=99),
            PlatformShare(name="Vimeo", count=1, percent=1),
        ),
    )
    texts = _texts(_dialog(qtbot, stats))
    assert "100 %" not in texts
    assert "99 %" in texts
    assert "1 %" in texts


def test_mode_legend_honest_with_one_audio(qtbot) -> None:
    texts = _texts(_dialog(qtbot, _stats(video_count=399, audio_count=1)))
    assert "Vidéo 99 %" in texts
    assert "Audio 1 %" in texts


def test_mode_legend_video_only(qtbot) -> None:
    dialog = _dialog(qtbot, _stats(video_count=10, audio_count=0))
    assert "mode" in dialog.screen_keys()
    texts = _texts(dialog)
    assert "Vidéo 100 %" in texts
    assert "Audio 0 %" in texts
