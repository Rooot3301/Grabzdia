"""« Quoi de neuf » : nouveautés de la version installée, une fois au premier
lancement. Le texte vient de CHANGELOG.md (livré avec l'appli, lu hors ligne)."""
from __future__ import annotations

from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QTextBrowser, QVBoxLayout, QWidget

from app.ui.widgets import eyebrow_label


def display_version(version: str) -> str:
    """« 1.3.0-evo.5 » → « 1.3.0 · beta evo.5 » : le titre se coupe à l'espace,
    pas au milieu de la version."""
    base, sep, suffix = version.partition("-")
    return f"{base} · beta {suffix}" if sep else version


class WhatsNewDialog(QDialog):
    def __init__(self, version: str, notes: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Quoi de neuf")
        self.setModal(True)
        self.setMinimumWidth(480)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 26, 28, 22)
        layout.setSpacing(12)
        layout.addWidget(eyebrow_label("Mise à jour installée"))
        title = QLabel(f"Quoi de neuf dans Grabzdia {display_version(version)}")
        title.setObjectName("pageTitle")
        title.setWordWrap(True)
        layout.addWidget(title)

        self.notes = QTextBrowser()
        self.notes.setOpenExternalLinks(True)
        self.notes.setMarkdown(notes)
        self.notes.setMinimumHeight(260)
        layout.addWidget(self.notes, 1)

        buttons = QHBoxLayout()
        buttons.addStretch()
        ok = QPushButton("C’est parti")
        ok.setObjectName("primaryButton")
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        buttons.addWidget(ok)
        layout.addLayout(buttons)
