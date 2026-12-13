"""Fenêtre plein cadre du « Wrapped 2026 ».

Une suite d'écrans peints en dégradé (violet #7C5CFF → cyan #39C5FF), indépendants
du thème de l'application : gros chiffres, peu de mots, animations courtes.
Navigation : « Suivant », flèches, espace, clic ; fermeture uniquement par
`reject()` / `accept()` (✕, Échap, « Fermer »).
"""
from __future__ import annotations

import contextlib
from collections.abc import Callable, Sequence

from PySide6.QtCore import (
    QAbstractAnimation,
    QEasingCurve,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QRectF,
    QSize,
    Qt,
    QTimer,
    QUrl,
    QVariantAnimation,
)
from PySide6.QtGui import (
    QColor,
    QGuiApplication,
    QKeyEvent,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPixmap,
    QRadialGradient,
    QResizeEvent,
)
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from app.services.wrapped_service import (
    MAX_THUMBNAILS,
    WrappedStats,
    format_day,
    month_name,
    share_percent,
)
from app.utils.paths import wrapped_logo_path

VIOLET = "#7C5CFF"
CYAN = "#39C5FF"

# Un dégradé par écran (haut-gauche → bas-droite), tous dérivés du violet et du cyan.
GRADIENTS: dict[str, tuple[str, ...]] = {
    "welcome": ("#05021A", "#1E1260", "#4B33C9"),
    "total": ("#4A2FD6", VIOLET, CYAN),
    "month": ("#0E3B7A", "#1F7FC4", "#2FB2EE"),
    "platform": ("#1A1060", "#5A3BE8", "#2FA9E6"),
    "mode": ("#1A8FD0", "#5468EE", "#5A3BE8"),
    "new": ("#0A1F45", "#1D4F9E", VIOLET),
    "wall": ("#05021A", "#1A1060", "#3B2A99"),
    "outro": ("#05021A", "#24166B", "#1E8FCF"),
}

_MONTH_SHORT = (
    "janv.", "févr.", "mars", "avr.", "mai", "juin",
    "juil.", "août", "sept.", "oct.", "nov.", "déc.",
)

NEW_FEATURES = (
    "Télécharger un extrait : choisis un début et une fin, seul ce passage est téléchargé",
    "Conversion automatique : préréglages Montage (H.264) et Compacte (H.265)",
    "Ouvrir le dossier sélectionne directement le fichier",
)

FADE_MS = 300
COUNTER_MS = 1000
CRAB_DELAY_MS = 2000
CRAB_MS = 6000

_STYLE = """
QWidget { background: transparent; color: #FFFFFF;
          font-family: "Segoe UI Variable Display", "Segoe UI", sans-serif; }
QLabel#wrappedEyebrow { font-size: 12pt; font-weight: 700; color: rgba(255,255,255,0.72); }
QLabel#wrappedHuge { font-size: 112pt; font-weight: 900; }
QLabel#wrappedDisplay { font-size: 50pt; font-weight: 900; }
QLabel#wrappedTitle { font-size: 28pt; font-weight: 800; }
QLabel#wrappedSubtitle { font-size: 16pt; font-weight: 600; color: rgba(255,255,255,0.90); }
QLabel#wrappedBody { font-size: 13pt; color: rgba(255,255,255,0.82); }
QLabel#wrappedFeature { font-size: 13pt; font-weight: 600; }
QLabel#wrappedCrab { font-size: 30pt; }
QFrame#wrappedCard { background: rgba(255,255,255,0.11);
                     border: 1px solid rgba(255,255,255,0.18); border-radius: 16px; }
QPushButton#wrappedPrimary { background: #FFFFFF; color: #3B2A99; border: none;
    border-radius: 20px; padding: 10px 30px; min-height: 24px; font-size: 12pt; font-weight: 800; }
QPushButton#wrappedPrimary:hover { background: #ECE7FF; }
QPushButton#wrappedClose { background: rgba(255,255,255,0.14); color: #FFFFFF; border: none;
    border-radius: 20px; font-size: 13pt; font-weight: 700; }
QPushButton#wrappedClose:hover { background: rgba(255,255,255,0.28); }
"""

# Fenêtre basse (proche du minimum 800×560) : tout un cran plus petit.
COMPACT_BELOW = 700
_COMPACT_STYLE = """
QLabel#wrappedHuge { font-size: 84pt; }
QLabel#wrappedDisplay { font-size: 38pt; }
QLabel#wrappedTitle { font-size: 21pt; }
QLabel#wrappedSubtitle { font-size: 14pt; }
QLabel#wrappedBody, QLabel#wrappedFeature { font-size: 12pt; }
QLabel#wrappedCrab { font-size: 20pt; }
"""


# ---------------------------------------------------------------- helpers

def paint_gradient(painter: QPainter, rect: QRectF, key: str) -> None:
    stops = GRADIENTS.get(key, (VIOLET, CYAN))
    gradient = QLinearGradient(rect.topLeft(), rect.bottomRight())
    for i, color in enumerate(stops):
        gradient.setColorAt(i / (len(stops) - 1), QColor(color))
    painter.fillRect(rect, gradient)
    # Halo doux en haut à droite pour donner de la profondeur.
    glow = QRadialGradient(QPointF(rect.right(), rect.top()), max(rect.width(), rect.height()) * 0.7)
    glow.setColorAt(0.0, QColor(255, 255, 255, 34))
    glow.setColorAt(1.0, QColor(255, 255, 255, 0))
    painter.fillRect(rect, glow)


def _label(text: str, role: str, align: Qt.AlignmentFlag = Qt.AlignmentFlag.AlignCenter) -> QLabel:
    label = QLabel(text)
    label.setObjectName(role)
    label.setAlignment(align)
    label.setWordWrap(role not in ("wrappedHuge", "wrappedCrab"))
    return label


def _primary_button(text: str) -> QPushButton:
    button = QPushButton(text)
    button.setObjectName("wrappedPrimary")
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    button.setAutoDefault(False)
    return button


def _logo_label(size: int) -> QLabel | None:
    """Logo officiel aux coins arrondis ; rien si le fichier manque."""
    path = wrapped_logo_path()
    source = QPixmap(str(path)) if path.exists() else QPixmap()
    if source.isNull():
        return None
    screen = QGuiApplication.primaryScreen()
    ratio = screen.devicePixelRatio() if screen else 1.0
    side = round(size * ratio)
    target = QPixmap(side, side)
    target.fill(Qt.GlobalColor.transparent)
    painter = QPainter(target)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    clip = QPainterPath()
    clip.addRoundedRect(QRectF(0, 0, side, side), side * 0.24, side * 0.24)
    painter.setClipPath(clip)
    painter.drawPixmap(0, 0, source.scaled(
        side, side, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
        Qt.TransformationMode.SmoothTransformation,
    ))
    painter.end()
    target.setDevicePixelRatio(ratio)
    label = QLabel()
    label.setPixmap(target)
    label.setFixedSize(size, size)
    return label


def plural(count: int, word: str) -> str:
    return f"{count} {word}{'s' if count > 1 else ''}"


def usage_sentence(stats: WrappedStats) -> str:
    parts = []
    if stats.section_count > 0:
        parts.append(plural(stats.section_count, "extrait"))
    if stats.conversion_count > 0:
        parts.append(plural(stats.conversion_count, "conversion"))
    return f"Tu as déjà fait {' et '.join(parts)}" if parts else ""


def mode_phrase(video: int, audio: int) -> str:
    both = video + audio
    if both and video / both >= 0.7:
        return "Team vidéo"
    if both and audio / both >= 0.7:
        return "Team audio"
    return "Un peu des deux"


# ---------------------------------------------------------------- painted widgets

class _Screen(QWidget):
    """Un écran : peint son dégradé ; un clic gauche passe au suivant."""

    def __init__(self, key: str, on_click: Callable[[], None], max_width: int = 820) -> None:
        super().__init__()
        self.key = key
        self._on_click = on_click
        # Colonne centrée de largeur bornée. Les labels y prennent toute la
        # largeur (sans alignement) : sinon le retour à la ligne tronque le texte.
        outer = QHBoxLayout(self)
        outer.setContentsMargins(72, 64, 72, 96)
        column = QWidget()
        column.setMaximumWidth(max_width)
        outer.addStretch(1)
        outer.addWidget(column, 100)
        outer.addStretch(1)
        self.content = QVBoxLayout(column)
        self.content.setContentsMargins(0, 0, 0, 0)
        self.content.setSpacing(14)
        self.content.addStretch(1)

    def finish(self) -> None:
        self.content.addStretch(1)

    def add(self, widget: QWidget, spacing_before: int = 0, center: bool = False) -> None:
        if spacing_before:
            self.content.addSpacing(spacing_before)
        if center:
            self.content.addWidget(widget, 0, Qt.AlignmentFlag.AlignHCenter)
        else:
            self.content.addWidget(widget)

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 (API Qt)
        painter = QPainter(self)
        paint_gradient(painter, QRectF(self.rect()), self.key)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 (API Qt)
        if event.button() == Qt.MouseButton.LeftButton:
            self._on_click()
        super().mousePressEvent(event)


class _Animated(QWidget):
    """Widget peint dont `progress` (0 → 1) est animé à l'arrivée sur l'écran."""

    def __init__(self) -> None:
        super().__init__()
        self.progress = 1.0

    def set_progress(self, value: float) -> None:
        self.progress = value
        self.update()


class _Bar(_Animated):
    """Barre arrondie à segments (fraction, couleur) sur un rail translucide."""

    def __init__(self, segments: Sequence[tuple[float, str]], height: int = 14) -> None:
        super().__init__()
        self.segments = list(segments)
        self.setFixedHeight(height)
        self.setMinimumWidth(320)

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 (API Qt)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect())
        radius = rect.height() / 2
        track = QPainterPath()
        track.addRoundedRect(rect, radius, radius)
        painter.fillPath(track, QColor(255, 255, 255, 46))
        painter.setClipPath(track)
        x = rect.left()
        for fraction, color in self.segments:
            width = rect.width() * fraction * self.progress
            if fraction > 0:
                # Une petite part reste visible (au moins 4 px une fois déroulée).
                width = max(width, 4 * self.progress)
            painter.fillRect(QRectF(x, rect.top(), width, rect.height()), QColor(color))
            x += width


class _MonthChart(_Animated):
    """Histogramme des mois, du premier mois actif jusqu'à décembre."""

    def __init__(self, by_month: Sequence[int], first_month: int, top_month: int) -> None:
        super().__init__()
        self.months = list(range(first_month, 13))
        self.values = [by_month[m - 1] for m in self.months]
        self.top_month = top_month
        self.setMinimumSize(420, 230)

    def sizeHint(self) -> QSize:  # noqa: N802 (API Qt)
        return QSize(min(760, 76 * len(self.months) + 40), 240)

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 (API Qt)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        font = painter.font()
        font.setPointSizeF(10.5)
        font.setBold(True)
        painter.setFont(font)
        count = len(self.months)
        slot = self.width() / count
        bar_width = min(56.0, slot * 0.62)
        top_space, bottom_space = 28.0, 30.0
        chart_height = self.height() - top_space - bottom_space
        peak = max(self.values) or 1
        for i, (month, value) in enumerate(zip(self.months, self.values, strict=True)):
            highlighted = month == self.top_month
            height = max(4.0, chart_height * value / peak * self.progress)
            x = i * slot + (slot - bar_width) / 2
            y = top_space + chart_height - height
            path = QPainterPath()
            path.addRoundedRect(QRectF(x, y, bar_width, height), 10, 10)
            painter.fillPath(path, QColor(255, 255, 255, 255 if highlighted else 92))
            painter.setPen(QColor(255, 255, 255, 255 if highlighted else 170))
            if value and self.progress > 0.98:
                painter.drawText(QRectF(x - 20, y - 26, bar_width + 40, 22),
                                 Qt.AlignmentFlag.AlignCenter, str(value))
            painter.drawText(QRectF(i * slot, self.height() - bottom_space + 6, slot, 22),
                             Qt.AlignmentFlag.AlignCenter, _MONTH_SHORT[month - 1])


class _Mosaic(_Animated):
    """Mosaïque de miniatures ; les tuiles apparaissent une à une."""

    def __init__(self, count: int) -> None:
        super().__init__()
        self.pixmaps: list[QPixmap | None] = [None] * count
        self.columns = 3 if count <= 6 else 4 if count <= 12 else 6
        self.setMinimumSize(560, 300)

    def set_pixmap(self, index: int, pixmap: QPixmap) -> None:
        self.pixmaps[index] = pixmap
        self.update()

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 (API Qt)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        count = len(self.pixmaps)
        rows = -(-count // self.columns)
        gap = 12.0
        tile_w = (self.width() - gap * (self.columns - 1)) / self.columns
        tile_h = tile_w * 9 / 16
        if rows * tile_h + gap * (rows - 1) > self.height():
            tile_h = (self.height() - gap * (rows - 1)) / rows
            tile_w = tile_h * 16 / 9
        total_w = tile_w * self.columns + gap * (self.columns - 1)
        total_h = tile_h * rows + gap * (rows - 1)
        left = (self.width() - total_w) / 2
        top = (self.height() - total_h) / 2
        revealed = self.progress * count
        for i, pixmap in enumerate(self.pixmaps):
            alpha = min(1.0, max(0.0, revealed - i))
            if alpha <= 0:
                continue
            row, col = divmod(i, self.columns)
            rect = QRectF(left + col * (tile_w + gap), top + row * (tile_h + gap), tile_w, tile_h)
            shrink = (1 - alpha) * 10
            rect.adjust(shrink, shrink, -shrink, -shrink)
            painter.setOpacity(alpha)
            path = QPainterPath()
            path.addRoundedRect(rect, 10, 10)
            painter.save()
            painter.setClipPath(path)
            if pixmap is None or pixmap.isNull():
                gradient = QLinearGradient(rect.topLeft(), rect.bottomRight())
                gradient.setColorAt(0, QColor(VIOLET if i % 2 == 0 else CYAN))
                gradient.setColorAt(1, QColor(CYAN if i % 2 == 0 else VIOLET))
                painter.fillRect(rect, gradient)
            else:
                scaled = pixmap.scaled(
                    round(rect.width()), round(rect.height()),
                    Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                    Qt.TransformationMode.SmoothTransformation,
                )
                painter.drawPixmap(
                    QPointF(rect.center().x() - scaled.width() / 2,
                            rect.center().y() - scaled.height() / 2),
                    scaled,
                )
            painter.restore()


class _Dots(QWidget):
    """Points de progression : un par écran, l'écran courant en pilule."""

    def __init__(self, count: int) -> None:
        super().__init__()
        self.count = count
        self.current = 0
        self.setFixedSize(max(1, count) * 16 + 16, 12)

    def set_current(self, index: int) -> None:
        self.current = index
        self.update()

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 (API Qt)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        x = 0.0
        for i in range(self.count):
            active = i == self.current
            width = 24.0 if active else 8.0
            painter.setBrush(QColor(255, 255, 255, 255 if active else 100))
            painter.drawRoundedRect(QRectF(x, 2, width, 8), 4, 4)
            x += width + 8


# ---------------------------------------------------------------- dialog

class WrappedDialog(QDialog):
    def __init__(self, stats: WrappedStats, display_name: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._stats = stats
        self._name = display_name.strip()
        self.setObjectName("wrappedDialog")
        self.setWindowTitle("Grabzdia — Ton année 2026")
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Dialog)
        self.setModal(True)
        self.setMinimumSize(800, 560)
        self.setStyleSheet(_STYLE)
        if parent is not None:
            self.setGeometry(parent.window().geometry())
        else:
            self.resize(1040, 700)

        self._compact = False
        self._animations: dict[str, QAbstractAnimation] = {}
        self._enter_hooks: dict[str, Callable[[], None]] = {}
        self._replies: list[QNetworkReply] = []
        self._mosaic: _Mosaic | None = None
        self._crab_done = False
        self._crab_timer = QTimer(self)
        self._crab_timer.setSingleShot(True)
        self._crab_timer.setInterval(CRAB_DELAY_MS)
        self._crab_timer.timeout.connect(self._start_crab)

        self._stack = QStackedWidget(self)
        self._screens: list[_Screen] = []
        for key in self._wanted_keys():
            screen = _Screen(key, self.next_screen, 1100 if key == "wall" else 820)
            getattr(self, f"_build_{key}")(screen)
            screen.finish()
            self._screens.append(screen)
            self._stack.addWidget(screen)
        self._index = 0
        self._backdrop = self._screens[0].key

        self._close_button = QPushButton("✕", self)
        self._close_button.setObjectName("wrappedClose")
        self._close_button.setFixedSize(40, 40)
        self._close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._close_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._close_button.setAutoDefault(False)
        self._close_button.clicked.connect(self.reject)
        self._next_button = _primary_button("Suivant")
        self._next_button.setParent(self)
        self._next_button.clicked.connect(self.next_screen)
        self._dots = _Dots(len(self._screens))
        self._dots.setParent(self)
        self._sync_chrome()

        if self._mosaic is not None:
            self._start_thumbnail_fetch()

    # ---- interface publique

    def screen_keys(self) -> list[str]:
        return [screen.key for screen in self._screens]

    def current_index(self) -> int:
        return self._index

    def screen_widget(self, key: str) -> QWidget:
        return self._screens[self.screen_keys().index(key)]

    def next_screen(self) -> None:
        self._go_to(self._index + 1)

    def previous_screen(self) -> None:
        self._go_to(self._index - 1)

    # ---- choix des écrans

    def _wanted_keys(self) -> list[str]:
        s = self._stats
        active_months = sum(1 for count in s.by_month if count)
        keys = ["welcome", "total"]
        if active_months > 1 and s.first_date is not None and s.top_month is not None:
            keys.append("month")
        if s.platforms:
            keys.append("platform")
        if s.video_count + s.audio_count > 0:
            keys.append("mode")
        keys.append("new")
        if len(s.thumbnails) >= 4:
            keys.append("wall")
        keys.append("outro")
        return keys

    # ---- construction des écrans

    def _build_welcome(self, screen: _Screen) -> None:
        logo = _logo_label(150)
        if logo is not None:
            screen.add(logo, center=True)
        greeting = f"Salut {self._name} 👋" if self._name else "Salut 👋"
        title = _label(greeting, "wrappedDisplay")
        screen.add(title, 22)
        screen.add(_label("Voici ton année 2026 sur Grabzdia", "wrappedSubtitle"))

    def _build_total(self, screen: _Screen) -> None:
        s = self._stats
        screen.add(_label("En 2026, tu as fait", "wrappedEyebrow"))
        counter = _label(str(s.total), "wrappedHuge")
        screen.add(counter)
        word = "téléchargement" if s.total == 1 else "téléchargements"
        screen.add(_label(word, "wrappedTitle"))
        # Un « record » d'un seul téléchargement sonne faux : affiché à partir de 2.
        if s.record_day is not None and s.record_day_count >= 2:
            record = f"Ton record : {s.record_day_count} le {format_day(s.record_day)}"
            screen.add(_label(record, "wrappedSubtitle"), 18)
        if s.truncated:
            screen.add(_label(f"Sur tes {s.total} derniers téléchargements", "wrappedBody"))
        elif s.first_date is not None:
            screen.add(_label(f"Depuis le {format_day(s.first_date)}", "wrappedBody"))

        def enter() -> None:
            self._animate("total", lambda v: counter.setText(str(round(v))), 0, s.total, COUNTER_MS)

        self._enter_hooks["total"] = enter

    def _build_month(self, screen: _Screen) -> None:
        s = self._stats
        assert s.first_date is not None and s.top_month is not None
        screen.add(_label("Ton rythme", "wrappedEyebrow"))
        screen.add(_label(f"Ton mois le plus chargé : {month_name(s.top_month)}", "wrappedTitle"))
        chart = _MonthChart(s.by_month, s.first_date.month, s.top_month)
        screen.add(chart, 24, center=True)
        self._enter_hooks["month"] = lambda: self._animate("month", chart.set_progress, 0.0, 1.0, 900)

    def _build_platform(self, screen: _Screen) -> None:
        s = self._stats
        screen.add(_label("Tes sources", "wrappedEyebrow"))
        screen.add(_label(f"Ta plateforme préférée : {s.platforms[0].name}", "wrappedTitle"))
        rows = QWidget()
        rows.setFixedWidth(560)
        layout = QVBoxLayout(rows)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        bars: list[_Bar] = []
        for rank, share in enumerate(s.platforms):
            head = QHBoxLayout()
            name = _label(f"{rank + 1}. {share.name}", "wrappedSubtitle", Qt.AlignmentFlag.AlignLeft)
            head.addWidget(name, 1)
            head.addWidget(_label(f"{share.percent} %", "wrappedSubtitle", Qt.AlignmentFlag.AlignRight))
            layout.addLayout(head)
            bar = _Bar([(share.percent / 100, "#FFFFFF" if rank == 0 else "#D7E9FF")], 12)
            bars.append(bar)
            layout.addWidget(bar)
            layout.addSpacing(10)
        screen.add(rows, 28, center=True)

        def set_all(value: float) -> None:
            for bar in bars:
                bar.set_progress(value)

        self._enter_hooks["platform"] = lambda: self._animate("platform", set_all, 0.0, 1.0, 900)

    def _build_mode(self, screen: _Screen) -> None:
        s = self._stats
        both = s.video_count + s.audio_count
        video_pct = share_percent(s.video_count, both)
        audio_pct = 100 - video_pct if both else 0
        screen.add(_label("Ton style", "wrappedEyebrow"))
        screen.add(_label(mode_phrase(s.video_count, s.audio_count), "wrappedDisplay"))
        bar = _Bar([(video_pct / 100, "#FFFFFF"), (audio_pct / 100, CYAN)], 30)
        bar.setFixedWidth(560)
        screen.add(bar, 28, center=True)
        legend = QWidget()
        legend.setFixedWidth(560)
        legend_layout = QHBoxLayout(legend)
        legend_layout.setContentsMargins(0, 0, 0, 0)
        legend_layout.addWidget(_label(f"Vidéo {video_pct} %", "wrappedSubtitle", Qt.AlignmentFlag.AlignLeft))
        legend_layout.addWidget(_label(f"Audio {audio_pct} %", "wrappedSubtitle", Qt.AlignmentFlag.AlignRight))
        screen.add(legend, center=True)
        self._enter_hooks["mode"] = lambda: self._animate("mode", bar.set_progress, 0.0, 1.0, COUNTER_MS)

    def _build_new(self, screen: _Screen) -> None:
        screen.add(_label("Quoi de neuf", "wrappedEyebrow"))
        screen.add(_label("Nouveau dans la 1.3.0", "wrappedTitle"))
        for i, text in enumerate(NEW_FEATURES):
            card = QFrame()
            card.setObjectName("wrappedCard")
            layout = QHBoxLayout(card)
            layout.setContentsMargins(22, 14, 22, 14)
            layout.addWidget(_label(text, "wrappedFeature", Qt.AlignmentFlag.AlignLeft))
            screen.add(card, 18 if i == 0 else 0)
        usage = usage_sentence(self._stats)
        if usage:
            screen.add(_label(usage, "wrappedSubtitle"), 18)

    def _build_wall(self, screen: _Screen) -> None:
        screen.add(_label("Ton année en images", "wrappedTitle"))
        count = min(len(self._stats.thumbnails), MAX_THUMBNAILS)
        mosaic = _Mosaic(count)
        mosaic.progress = 0.0
        self._mosaic = mosaic
        screen.content.addSpacing(16)
        screen.content.addWidget(mosaic, 4)
        duration = min(1400, 300 + 60 * count)
        self._enter_hooks["wall"] = lambda: self._animate("wall", mosaic.set_progress, 0.0, 1.0, duration)

    def _build_outro(self, screen: _Screen) -> None:
        logo = _logo_label(90)
        if logo is not None:
            screen.add(logo, center=True)
        screen.add(_label("Grabzdia a dépassé les 100 téléchargements.", "wrappedTitle"), 16)
        screen.add(_label("Merci d'avoir fait partie de l'aventure.", "wrappedSubtitle"))
        screen.add(_label("C'est que le début.", "wrappedDisplay"), 18)
        screen.add(_label("Rendez-vous en 2027.", "wrappedSubtitle"))
        close = _primary_button("Fermer")
        close.clicked.connect(self.accept)
        self._outro_close = close
        screen.add(close, 22, center=True)
        self._outro = screen
        self._crab = _label("🦀", "wrappedCrab")
        self._crab.setParent(screen)
        self._crab.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._crab.ensurePolished()
        self._crab.adjustSize()
        self._crab.move(-self._crab.width() - 20, 0)
        self._enter_hooks["outro"] = self._crab_timer.start

    # ---- navigation et animations

    def _go_to(self, index: int) -> None:
        if index == self._index or not 0 <= index < len(self._screens):
            return
        self._backdrop = self._screens[self._index].key
        self._index = index
        screen = self._screens[index]
        self._stack.setCurrentWidget(screen)
        effect = QGraphicsOpacityEffect(screen)
        effect.setOpacity(0.0)
        screen.setGraphicsEffect(effect)
        fade = QPropertyAnimation(effect, b"opacity", self)
        fade.setDuration(FADE_MS)
        fade.setStartValue(0.0)
        fade.setEndValue(1.0)
        fade.setEasingCurve(QEasingCurve.Type.OutCubic)
        fade.finished.connect(lambda s=screen: self._drop_effect(s))
        self._start("fade", fade)
        self._sync_chrome()
        self.update()
        hook = self._enter_hooks.get(screen.key)
        if hook is not None:
            hook()

    @staticmethod
    def _drop_effect(screen: QWidget) -> None:
        # Effet désactivé une fois le fondu fini : rendu direct, sans coût.
        with contextlib.suppress(RuntimeError):
            effect = screen.graphicsEffect()
            if effect is not None:
                effect.setEnabled(False)

    def _animate(self, name: str, setter: Callable[[float], object], start: float, end: float,
                 duration: int) -> None:
        animation = QVariantAnimation(self)
        animation.setStartValue(float(start))
        animation.setEndValue(float(end))
        animation.setDuration(duration)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        animation.valueChanged.connect(lambda value: setter(float(value)))
        setter(float(start))
        self._start(name, animation)

    def _start(self, name: str, animation: QAbstractAnimation) -> None:
        previous = self._animations.pop(name, None)
        if previous is not None:
            previous.stop()
            previous.deleteLater()
        self._animations[name] = animation
        animation.start()

    def _start_crab(self) -> None:
        if self._crab_done or self._screens[self._index].key != "outro":
            return
        self._crab_done = True
        screen = self._outro
        self._crab.adjustSize()
        # Dans la bande libre entre le bouton « Fermer » et les points.
        band_top = self._outro_close.mapTo(screen, QPoint(0, self._outro_close.height())).y()
        band_bottom = self._dots.y()
        y = band_top + max(0, (band_bottom - band_top - self._crab.height()) // 2)
        walk = QPropertyAnimation(self._crab, b"pos", self)
        walk.setDuration(CRAB_MS)
        walk.setStartValue(QPoint(-self._crab.width() - 20, y))
        walk.setEndValue(QPoint(screen.width() + 20, y))
        self._crab.raise_()
        self._start("crab", walk)

    # ---- miniatures

    def _start_thumbnail_fetch(self) -> None:
        manager = QNetworkAccessManager(self)
        for index, url in enumerate(self._stats.thumbnails[:MAX_THUMBNAILS]):
            parsed = QUrl(url.strip())
            if parsed.scheme().lower() not in ("http", "https"):
                continue
            request = QNetworkRequest(parsed)
            request.setTransferTimeout(10000)
            reply = manager.get(request)
            self._replies.append(reply)
            reply.finished.connect(lambda r=reply, i=index: self._on_thumbnail_ready(r, i))

    def _on_thumbnail_ready(self, reply: QNetworkReply, index: int) -> None:
        pixmap = QPixmap()
        loaded = pixmap.loadFromData(reply.readAll())
        reply.deleteLater()
        if not loaded or pixmap.isNull() or self._mosaic is None:
            return
        # Le dialogue a pu être fermé et détruit entre le GET et la réponse.
        with contextlib.suppress(RuntimeError):
            self._mosaic.set_pixmap(index, pixmap)

    # ---- événements Qt

    def done(self, result: int) -> None:
        self._crab_timer.stop()
        for animation in self._animations.values():
            animation.stop()
        for reply in self._replies:
            with contextlib.suppress(RuntimeError):
                if reply.isRunning():
                    reply.abort()
        super().done(result)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 (API Qt)
        key = event.key()
        if key in (Qt.Key.Key_Right, Qt.Key.Key_Space):
            self.next_screen()
        elif key == Qt.Key.Key_Left:
            self.previous_screen()
        else:
            super().keyPressEvent(event)

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 (API Qt)
        # Fond du fondu : le dégradé de l'écran précédent.
        painter = QPainter(self)
        paint_gradient(painter, QRectF(self.rect()), self._backdrop)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 (API Qt)
        super().resizeEvent(event)
        self._sync_chrome()

    def _sync_chrome(self) -> None:
        width, height = self.width(), self.height()
        compact = height < COMPACT_BELOW
        if compact != self._compact:
            self._compact = compact
            self.setStyleSheet(_STYLE + (_COMPACT_STYLE if compact else ""))
        self._stack.setGeometry(self.rect())
        self._close_button.move(width - self._close_button.width() - 20, 20)
        self._next_button.adjustSize()
        self._next_button.move(width - self._next_button.width() - 32,
                               height - self._next_button.height() - 26)
        self._next_button.setVisible(self._index < len(self._screens) - 1)
        self._dots.set_current(self._index)
        dots_y = self._next_button.y() + (self._next_button.height() - self._dots.height()) // 2
        self._dots.move((width - self._dots.width()) // 2, dots_y)
        for widget in (self._close_button, self._next_button, self._dots):
            widget.raise_()
