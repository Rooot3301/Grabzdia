from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import uuid4


class DownloadStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass(slots=True)
class DownloadJob:
    url: str
    title: str
    mode: str
    quality: str
    output_format: str
    destination: str
    filename_template: str
    id: str = field(default_factory=lambda: str(uuid4()))
    status: DownloadStatus = DownloadStatus.QUEUED
    progress: float = 0.0
    speed: str = ""
    eta: str = ""
    downloaded: str = ""
    total: str = ""
    created_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    finished_at: str = ""
    error: str = ""
    final_path: str = ""
    video_codec: str = "auto"
    audio_bitrate: str = "320"
    subtitles: bool = False
    auto_subtitles: bool = False
    embed_subtitles: bool = False
    embed_thumbnail: bool = True
    embed_metadata: bool = True
    playlist: bool = False
    keep_temporary: bool = False
    use_archive: bool = False
    error_hint: str = ""
    error_output: str = ""
    sponsorblock: bool = False
    # URL de la miniature récupérée à l'analyse ; conservée dans l'historique
    # pour que la page Accueil puisse afficher un aperçu sans re-fetcher
    # les métadonnées du média (ce qui peut échouer si la vidéo a été
    # supprimée entre-temps).
    thumbnail_url: str = ""
    # Extrait à télécharger, en secondes depuis le début du média. 0/0 (ou
    # fin ≤ début) = média entier. Voir has_section().
    section_start: int = 0
    section_end: int = 0
    # Conversion après téléchargement : "" (aucune), "edit" (Montage H.264)
    # ou "compact" (Compacte H.265). `phase` vaut "convert" pendant la
    # conversion (la tâche reste RUNNING) ; `encoder` = encodeur FFmpeg utilisé.
    conversion: str = ""
    phase: str = ""
    encoder: str = ""
    # Vrai quand yt-dlp a sauté le média, déjà noté dans l'archive anti-doublons :
    # la tâche se termine sans erreur mais sans fichier (status COMPLETED).
    already_archived: bool = False

    def has_section(self) -> bool:
        return self.section_end > self.section_start >= 0

    def section_length(self) -> int:
        return self.section_end - self.section_start if self.has_section() else 0

    def to_dict(self) -> dict[str, object]:
        data = asdict(self)
        data["status"] = self.status.value
        return data

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> DownloadJob:
        allowed = cls.__dataclass_fields__.keys()
        kwargs: dict[str, Any] = {key: data[key] for key in allowed if key in data}
        if "status" in kwargs and not isinstance(kwargs["status"], DownloadStatus):
            kwargs["status"] = DownloadStatus(str(kwargs["status"]))
        return cls(**kwargs)
