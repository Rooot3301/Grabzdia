from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QProgressBar, QPushButton, QVBoxLayout, QWidget

from app.models.download_job import DownloadJob, DownloadStatus
from app.services.conversion_service import ENCODER_LABELS, PRESET_LABELS
from app.services.disk_service import DiskService
from app.ui.widgets import ARCHIVED_DETAILS, status_label
from app.utils.timecode import format_timecode


class DownloadItemWidget(QFrame):
    cancel_requested = Signal(str)
    retry_requested = Signal(str)
    open_requested = Signal(str)
    play_requested = Signal(str)
    details_requested = Signal(str)

    def __init__(self, job: DownloadJob, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("downloadCard")
        self.job_id = job.id
        self.title = QLabel()
        self.title.setObjectName("itemTitle")
        self.status = QLabel()
        self.status.setObjectName("statusPill")
        self.details = QLabel()
        self.details.setObjectName("mutedText")
        # Le message d'archive est long : retour à la ligne plutôt qu'une carte
        # qui imposerait sa largeur à la fenêtre.
        self.details.setWordWrap(True)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.cancel = QPushButton("Annuler")
        self.retry = QPushButton("Relancer")
        self.play = QPushButton("Lire")
        self.play.setObjectName("primaryButton")
        self.open = QPushButton("Ouvrir le dossier")
        self.details_button = QPushButton("Détails")

        heading = QHBoxLayout()
        heading.addWidget(self.title, 1)
        heading.addWidget(self.status)
        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(self.details_button)
        buttons.addWidget(self.cancel)
        buttons.addWidget(self.retry)
        buttons.addWidget(self.play)
        buttons.addWidget(self.open)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.addLayout(heading)
        layout.addWidget(self.details)
        layout.addWidget(self.bar)
        layout.addLayout(buttons)
        self.cancel.clicked.connect(lambda: self.cancel_requested.emit(self.job_id))
        self.retry.clicked.connect(lambda: self.retry_requested.emit(self.job_id))
        self.open.clicked.connect(lambda: self.open_requested.emit(self.job_id))
        self.play.clicked.connect(lambda: self.play_requested.emit(self.job_id))
        self.details_button.clicked.connect(lambda: self.details_requested.emit(self.job_id))
        self.update_job(job)

    def update_job(self, job: DownloadJob) -> None:
        self.title.setText(job.title)
        converting = job.status == DownloadStatus.RUNNING and job.phase == "convert"
        self.status.setText("Conversion" if converting else status_label(job.status, job.already_archived))
        self.status.setProperty("state", job.status.value)
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)
        self.bar.setValue(round(job.progress))
        transfer = " · ".join(value for value in (job.downloaded, job.total, job.speed, f"ETA {job.eta}" if job.eta else "") if value)
        details = f"{job.mode.upper()} · {job.quality} · {job.output_format.upper()}"
        if job.has_section():
            details += f" · Extrait {format_timecode(job.section_start)} → {format_timecode(job.section_end)}"
        if job.conversion in PRESET_LABELS and job.conversion:
            details += f" · {PRESET_LABELS[job.conversion]}"
            if job.encoder in ENCODER_LABELS:
                details += f" · {ENCODER_LABELS[job.encoder]}"
        note = job.error or (ARCHIVED_DETAILS if job.already_archived else "")
        # Passage à la ligne seulement pour une note : pendant le téléchargement,
        # la ligne change à chaque tick et la carte sauterait de hauteur.
        self.details.setWordWrap(bool(note))
        self.details.setText(details + (f"   {transfer}" if transfer else "") + (f" — {note}" if note else ""))
        self.cancel.setVisible(job.status in {DownloadStatus.RUNNING, DownloadStatus.QUEUED, DownloadStatus.PAUSED})
        self.retry.setVisible(job.status in {DownloadStatus.FAILED, DownloadStatus.CANCELLED})
        self.open.setVisible(job.status == DownloadStatus.COMPLETED and not job.already_archived)
        self.details_button.setVisible(job.status == DownloadStatus.FAILED and bool(job.error))
        playable = job.status == DownloadStatus.COMPLETED and not job.already_archived and DiskService.resolve_media_path(job.final_path, job.destination) is not None
        self.play.setVisible(playable)
