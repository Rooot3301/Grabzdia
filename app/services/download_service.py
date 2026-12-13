from __future__ import annotations

import contextlib
from collections import deque
from datetime import UTC, datetime
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, QTimer, Signal


def _utf8_environment() -> QProcessEnvironment:
    """Force yt-dlp to emit UTF-8 so accented paths/titles are decoded correctly."""
    environment = QProcessEnvironment.systemEnvironment()
    environment.insert("PYTHONIOENCODING", "utf-8")
    environment.insert("PYTHONUTF8", "1")
    return environment

from app.constants import FINAL_PATH_PREFIX, PROGRESS_PREFIX, SPONSORBLOCK_CATEGORIES
from app.models.download_job import DownloadJob, DownloadStatus
from app.models.download_progress import DownloadProgress
from app.parsers.error_parser import diagnose
from app.parsers.progress_parser import parse_ffmpeg_progress, parse_progress
from app.services.binary_service import BinaryService
from app.services.conversion_runner import ConversionRunner
from app.services.disk_service import DiskService
from app.services.format_service import FormatService
from app.utils.filename import validate_output_template
from app.utils.paths import archive_path
from app.utils.process_output import decode_output
from app.utils.timecode import filename_stamp, format_timecode
from app.utils.url_validator import validate_media_url

TAIL_LINES = 50
# Extrait : yt-dlp délègue à FFmpeg, qui n'affiche sa progression que si on
# sort du mode silencieux ; on coupe son en-tête (URL signées, IP) et ses infos
# de flux pour ne garder que la ligne « time=… speed=… ».
SECTION_FFMPEG_ARGS = "ffmpeg_i1:-hide_banner -loglevel error -stats"
_EXT_SUFFIX = ".%(ext)s"
# Ligne écrite par yt-dlp quand il saute un média déjà noté dans l'archive
# (« [download] <id>: has already been recorded in the archive »).
ARCHIVE_SKIP_MARKER = "has already been recorded in the archive"


def section_output_template(template: str, start: int, end: int) -> str:
    """Ajoute « [extrait 00h05m00s-00h10m00s] » avant l'extension : sinon
    l'extrait porte le même nom que la vidéo entière et l'écrase."""
    position = template.rfind(_EXT_SUFFIX)
    if position < 0:
        return template
    return f"{template[:position]} [extrait {filename_stamp(start, end)}]{template[position:]}"


class DownloadRunner(QObject):
    progress = Signal(str, object)
    finished = Signal(str)
    failed = Signal(str, str)
    output = Signal(str)

    def __init__(self, job: DownloadJob, binaries: BinaryService, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.job = job
        self.binaries = binaries
        self.process: QProcess | None = None
        self.cancelled = False
        self.converter: ConversionRunner | None = None
        self.tail: deque[str] = deque(maxlen=TAIL_LINES)
        self.archive_skipped = False

    def arguments(self) -> list[str]:
        validate_media_url(self.job.url)
        validate_output_template(self.job.filename_template)
        section = self.job.has_section()
        template = self.job.filename_template
        if section:
            template = section_output_template(template, self.job.section_start, self.job.section_end)
        args = [
            "--newline",
            "--progress",
            "--progress-template",
            f"download:{PROGRESS_PREFIX}%(progress._percent_str)s|%(progress._downloaded_bytes_str)s|%(progress._total_bytes_str)s|%(progress._speed_str)s|%(progress._eta_str)s",
            "--print",
            f"after_move:{FINAL_PATH_PREFIX}%(filepath)s",
            "--paths",
            self.job.destination,
            "--output",
            template,
            "--continue",
            "--part",
        ]
        if section:
            start, end = format_timecode(self.job.section_start), format_timecode(self.job.section_end)
            args += [
                "--download-sections", f"*{start}-{end}",
                "--no-quiet",
                "--downloader-args", SECTION_FFMPEG_ARGS,
            ]
        # Les versions récentes de yt-dlp délèguent la résolution des URL
        # YouTube (SABR / EJS) à un runtime JavaScript ; sans ça on tombe
        # systématiquement sur HTTP 403. On force deno via son chemin
        # géré par le bootstrap pour ne pas dépendre d'un deno sur PATH.
        if self.binaries is not None:
            try:
                deno = self.binaries.locate("deno")
                args += ["--js-runtimes", f"deno:{deno}"]
            except Exception:  # noqa: BLE001 (locate lève BinaryNotFoundError, on tolère tout)
                pass
        if not self.job.playlist:
            args.append("--no-playlist")
        # Pour un extrait : pas d'archive (l'id noté bloquerait ensuite le
        # téléchargement complet) ni de SponsorBlock (segments horodatés sur la
        # vidéo entière, pas sur l'extrait).
        if self.job.use_archive and not section:
            # --print implique --quiet, qui tait la ligne « already been
            # recorded in the archive » : sans --no-quiet, un média sauté
            # finirait en « Terminé » sans fichier ni explication.
            args += ["--download-archive", str(archive_path()), "--no-quiet"]
        if self.job.sponsorblock and not section:
            args += ["--sponsorblock-remove", SPONSORBLOCK_CATEGORIES]
        if self.job.subtitles:
            args.append("--write-subs")
        if self.job.auto_subtitles:
            args.append("--write-auto-subs")
        if self.job.embed_subtitles and self.job.mode == "video":
            args.append("--embed-subs")
        if self.job.embed_thumbnail:
            args.append("--embed-thumbnail")
        if self.job.embed_metadata:
            args.append("--embed-metadata")
        if self.job.keep_temporary:
            args.append("--keep-video")
        if self.job.mode == "audio":
            args += ["-x", "--audio-format", self.job.output_format, "--audio-quality", f"{self.job.audio_bitrate}K"]
        else:
            args += [
                "-f",
                FormatService().video_selector(self.job.quality, self.job.output_format, self.job.video_codec),
                "--merge-output-format",
                FormatService.merge_format(self.job.output_format),
            ]
        args.append(self.job.url)
        return args

    def start(self) -> None:
        self.job.phase = ""
        self.job.encoder = ""
        self.job.already_archived = False
        self.archive_skipped = False
        try:
            program = str(self.binaries.locate("yt-dlp"))
            arguments = self.arguments()
        except Exception as error:
            # La tâche doit quitter QUEUED avant le signal : sinon le manager
            # la reprend aussitôt dans start_available et reboucle sans fin.
            self.job.status = DownloadStatus.FAILED
            self.job.finished_at = datetime.now(UTC).isoformat()
            self.failed.emit(self.job.id, str(error) or "Impossible de lancer le téléchargement.")
            return
        self.job.status = DownloadStatus.RUNNING
        self.process = QProcess(self)
        self.process.setProgram(program)
        self.process.setArguments(arguments)
        self.process.setProcessEnvironment(_utf8_environment())
        self.process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.process.readyReadStandardOutput.connect(self._read)
        self.process.finished.connect(self._done)
        self.process.errorOccurred.connect(self._process_error)
        self.process.start()

    def _process_error(self, error: QProcess.ProcessError) -> None:
        # Seul FailedToStart est terminal : pour Crashed (dont le kill d'une
        # annulation), Timedout, ReadError… QProcess émet ensuite `finished`,
        # et c'est _done qui fixe l'état final, une seule fois.
        if error != QProcess.ProcessError.FailedToStart:
            return
        if self.process:
            self.process.deleteLater()
            self.process = None
        self.job.finished_at = datetime.now(UTC).isoformat()
        if self.cancelled:
            self.job.status = DownloadStatus.CANCELLED
            self.failed.emit(self.job.id, "Téléchargement annulé.")
            return
        self.job.status = DownloadStatus.FAILED
        self.failed.emit(self.job.id, "Impossible d’exécuter yt-dlp.")

    def _read(self) -> None:
        assert self.process
        section_seconds = self.job.section_length()
        for raw in decode_output(self.process.readAllStandardOutput()).splitlines():
            parsed = parse_progress(raw)
            if parsed is None and section_seconds:
                # Stats FFmpeg (~2/s) : progression seulement, jamais dans les logs.
                parsed = parse_ffmpeg_progress(raw, section_seconds)
            if parsed:
                if parsed.final_path:
                    self.job.final_path = parsed.final_path
                self.progress.emit(self.job.id, parsed)
            else:
                if ARCHIVE_SKIP_MARKER in raw:
                    self.archive_skipped = True
                self.tail.append(raw)
                self.output.emit(raw)

    def _done(self, code: int, _status: QProcess.ExitStatus) -> None:
        if self.process:
            self.process.deleteLater()
            self.process = None
        # Playlist : quelques entrées sautées mais d'autres téléchargées (un
        # chemin final connu) restent un téléchargement normal.
        archived = code == 0 and not self.cancelled and self.archive_skipped and not self.job.final_path
        if code == 0 and not self.cancelled and not archived:
            source = self._conversion_source()
            if source:
                self._start_conversion(source)
                return
        self.job.finished_at = datetime.now(UTC).isoformat()
        if self.cancelled:
            self.job.status = DownloadStatus.CANCELLED
            self.failed.emit(self.job.id, "Téléchargement annulé.")
        elif code == 0:
            self.job.already_archived = archived
            self.job.status = DownloadStatus.COMPLETED
            self.finished.emit(self.job.id)
        else:
            self.job.status = DownloadStatus.FAILED
            diagnosis = diagnose(list(self.tail), code)
            self.job.error_hint = diagnosis.hint
            self.job.error_output = diagnosis.raw
            self.failed.emit(self.job.id, diagnosis.reason)

    # ---- conversion après téléchargement ------------------------------------
    def _conversion_source(self) -> Path | None:
        """Fichier à convertir, ou None si aucune conversion n'est à faire."""
        # Playlist : une seule tâche pour N fichiers, seul le dernier chemin est
        # connu — on ne convertit pas plutôt que de n'en convertir qu'un.
        if not self.job.conversion or self.job.mode != "video" or self.job.playlist:
            return None
        found = DiskService.resolve_media_path(self.job.final_path, self.job.destination)
        if not found:
            self.output.emit("Fichier téléchargé introuvable : conversion ignorée.")
            return None
        return Path(found)

    def _start_conversion(self, source: Path) -> None:
        job = self.job
        job.phase = "convert"
        job.progress = 0.0
        job.speed = job.eta = job.downloaded = job.total = ""
        self.progress.emit(job.id, DownloadProgress())
        self.converter = ConversionRunner(source, job.conversion, self.binaries, self)
        self.converter.progress.connect(lambda value: self.progress.emit(job.id, value))
        self.converter.output.connect(self.output)
        self.converter.encoder_chosen.connect(lambda encoder: setattr(job, "encoder", encoder))
        self.converter.finished.connect(self._conversion_finished)
        self.converter.failed.connect(self._conversion_failed)
        self.converter.start()

    def _conversion_finished(self, final_path: str, _note: str) -> None:
        self.job.final_path = final_path
        self.job.phase = ""
        self.job.progress = 100.0
        self.job.finished_at = datetime.now(UTC).isoformat()
        self.job.status = DownloadStatus.COMPLETED
        self.finished.emit(self.job.id)

    def _conversion_failed(self, reason: str, details: str) -> None:
        self.job.phase = ""
        self.job.finished_at = datetime.now(UTC).isoformat()
        self.job.status = DownloadStatus.FAILED
        self.job.error_hint = (
            "Le fichier téléchargé est intact. Relancez, ou choisissez « Aucune » conversion."
        )
        self.job.error_output = details
        self.failed.emit(self.job.id, reason)

    def _detach_converter(self) -> None:
        """Coupe le relai du converter : après annulation, ffmpeg peut encore
        émettre quelques lignes avant de mourir, elles ne doivent plus toucher
        la tâche (ni une relance qui réutilise le même objet DownloadJob)."""
        assert self.converter
        for signal in (self.converter.progress, self.converter.output, self.converter.encoder_chosen,
                       self.converter.finished, self.converter.failed):
            with contextlib.suppress(RuntimeError, TypeError):
                signal.disconnect()

    def shutdown(self) -> None:
        """Fermeture de l'appli : arrêter sans changer l'état de la tâche, qui
        reste RUNNING, est sauvegardée et reprendra au prochain lancement."""
        if self.converter:
            self._detach_converter()
            self.converter.abort()
            return
        self.cancel()

    def cancel(self) -> None:
        if self.converter:
            if self.job.status == DownloadStatus.CANCELLED:
                return
            self.cancelled = True
            self._detach_converter()
            self.converter.cancel()
            self.job.phase = ""
            self.job.finished_at = datetime.now(UTC).isoformat()
            self.job.status = DownloadStatus.CANCELLED
            self.failed.emit(self.job.id, "Téléchargement annulé.")
            return
        if not self.process:
            return
        self.cancelled = True
        self.process.terminate()
        QTimer.singleShot(2000, self._kill_if_running)

    def _kill_if_running(self) -> None:
        if self.process and self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill()


class DownloadManager(QObject):
    job_updated = Signal(object)
    job_finished = Signal(object)
    # Chaque ligne non-progression de yt-dlp, relayée telle quelle : c'est la
    # seule trace de ce qui s'est réellement passé quand un téléchargement échoue.
    job_output = Signal(str)

    def __init__(self, binaries: BinaryService, maximum: int = 2, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.binaries = binaries
        self.maximum = maximum
        self.jobs: list[DownloadJob] = []
        self.runners: dict[str, DownloadRunner] = {}
        # Vrai pendant start_available : un échec synchrone (failed émis depuis
        # runner.start() ou QProcess.start()) y ré-entrerait par _failed et
        # empilerait un cadre par tâche jusqu'au stack overflow natif.
        self._starting = False

    def enqueue(self, job: DownloadJob, start: bool = True) -> None:
        self.jobs.append(job)
        self.job_updated.emit(job)
        if start:
            self.start_available()

    def start_available(self) -> None:
        if self._starting:
            return  # la boucle en cours reprendra la place libérée
        self._starting = True
        try:
            while len(self.runners) < self.maximum:
                job = next((j for j in self.jobs if j.status == DownloadStatus.QUEUED), None)
                if not job:
                    break
                runner = DownloadRunner(job, self.binaries, self)
                self.runners[job.id] = runner
                runner.progress.connect(self._progress)
                runner.finished.connect(self._complete)
                runner.failed.connect(self._failed)
                runner.output.connect(self.job_output)
                runner.start()
                # Échec synchrone : job_finished est déjà parti, pas de mise à jour périmée.
                if self.runners.get(job.id) is runner:
                    self.job_updated.emit(job)
        finally:
            self._starting = False

    def _progress(self, job_id: str, value: DownloadProgress) -> None:
        job = self.find(job_id)
        job.progress = value.percent
        job.speed = value.speed
        job.eta = value.eta
        job.downloaded = value.downloaded
        job.total = value.total
        self.job_updated.emit(job)

    def _complete(self, job_id: str) -> None:
        job = self.find(job_id)
        self.runners.pop(job_id, None)
        self.job_updated.emit(job)
        self.job_finished.emit(job)
        self.start_available()

    def _failed(self, job_id: str, message: str) -> None:
        job = self.find(job_id)
        job.error = message
        self.runners.pop(job_id, None)
        self.job_updated.emit(job)
        self.job_finished.emit(job)
        self.start_available()

    def cancel(self, job_id: str) -> None:
        runner = self.runners.get(job_id)
        if runner:
            runner.cancel()
            return
        job = self.find(job_id)
        if job.status not in {DownloadStatus.QUEUED, DownloadStatus.PAUSED}:
            return
        # Tâche pas encore lancée : on la sort de la file comme une annulation
        # normale (job_finished → historique et file sauvegardée sans elle,
        # sinon elle reprendrait au prochain lancement).
        job.status = DownloadStatus.CANCELLED
        job.finished_at = datetime.now(UTC).isoformat()
        job.error = "Téléchargement annulé."
        self.job_updated.emit(job)
        self.job_finished.emit(job)

    def retry(self, job_id: str) -> None:
        job = self.find(job_id)
        job.status = DownloadStatus.QUEUED
        job.error = ""
        job.error_hint = ""
        job.error_output = ""
        job.already_archived = False
        job.progress = 0
        self.job_updated.emit(job)
        self.start_available()

    def find(self, job_id: str) -> DownloadJob:
        return next(j for j in self.jobs if j.id == job_id)

    def shutdown(self) -> None:
        for runner in list(self.runners.values()):
            runner.shutdown()
