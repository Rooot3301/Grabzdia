from __future__ import annotations

import logging
from datetime import date, datetime
from pathlib import Path
from typing import cast

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QTimer, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QIcon, QKeySequence, QPixmap
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import (
    QApplication,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QMainWindow,
    QMessageBox,
    QStackedWidget,
    QWidget,
)

from app.models.download_job import DownloadJob, DownloadStatus
from app.models.media_info import MediaInfo
from app.services.binary_service import BinaryService
from app.services.bootstrap_service import COMPONENTS
from app.services.bootstrap_worker import BootstrapWorker, start_worker
from app.services.changelog_service import load_section, should_show_whats_new
from app.services.disk_service import DiskService
from app.services.download_service import DownloadManager
from app.services.explorer_service import ExplorerService
from app.services.history_service import HistoryService
from app.services.metadata_service import MetadataService
from app.services.notification_service import NotificationService
from app.services.queue_service import QueueService
from app.services.settings_service import SettingsService
from app.services.taskbar_service import TaskbarProgress, average_progress
from app.services.update_service import UpdateCheckWorker, choose_update
from app.services.wrapped_service import compute_wrapped, mark_seen, should_auto_show
from app.services.year_stats_service import YearStatsService
from app.ui.error_dialog import ErrorDialog
from app.ui.pages import DashboardPage, DownloadPage, HistoryPage, SettingsPage
from app.ui.sidebar import Sidebar
from app.ui.theme import apply_theme
from app.ui.update_dialog import UpdateDialog
from app.ui.widgets import ARCHIVED_DETAILS, ARCHIVED_LABEL, status_label
from app.utils.filename import validate_output_template
from app.utils.logging_utils import redact_secrets
from app.utils.paths import app_icon_path, logo_path
from app.version import __version__


def _read_url_list_from_txt(path: Path) -> list[str]:
    """Return one URL per non-empty, non-comment line in a .txt playlist file.

    A line is dropped if it is blank after stripping, or starts with `#` — the
    convention lets people annotate their link lists without breaking imports.
    UTF-8 with `errors=replace` so a mis-encoded file at least yields something
    the user can see and correct rather than silently failing.
    """
    try:
        content = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    urls: list[str] = []
    for raw in content.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        urls.append(line)
    return urls


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Grabzdia")
        self.resize(1080, 900)
        self.setMinimumSize(900, 680)

        self.settings_service = SettingsService()
        self.settings = self.settings_service.load()
        self.history_service = HistoryService()
        self.year_stats_service = YearStatsService()
        self.queue_service = QueueService()
        self.binaries = BinaryService()
        self.metadata = MetadataService(self.binaries, self)
        self.manager = DownloadManager(self.binaries, self.settings.parallel_downloads, self)
        self.network = QNetworkAccessManager(self)
        self._thumbnail_generation = 0
        # Une mise à jour trouvée au démarrage attend la fin de l'accueil,
        # du Wrapped et du « Quoi de neuf » au lieu de s'empiler dessus.
        self._startup_dialogs_done = False
        self._pending_update: dict | None = None
        self.notifications = NotificationService(self._icon(), self)
        self.notifications.enabled = self.settings.notifications

        self.setAcceptDrops(True)
        self._build_ui()
        try:
            self.taskbar: TaskbarProgress | None = TaskbarProgress(int(self.winId()))
        except Exception:
            self.taskbar = None
        self._connect()
        self._shortcuts()
        self._refresh_binary_status()
        self._restore_queue()
        self._update_stats()
        self._maybe_auto_update()
        if self.settings.auto_check_updates:
            self._check_updates(silent=True)
        # Différé au prochain tick d'event loop pour que la fenêtre principale
        # soit visible avant la modale d'onboarding — sinon elle apparaît
        # avant qu'on ne voie sur quoi elle se pose.
        QTimer.singleShot(200, self._maybe_show_onboarding)

    # ---- construction ------------------------------------------------------
    def _build_ui(self) -> None:
        central = QWidget()
        layout = QHBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.sidebar = Sidebar()
        self.stack = QStackedWidget()

        self.dashboard_page = DashboardPage(self.history_service, self.settings)
        self.download_page = DownloadPage(self.settings)
        self.history_page = HistoryPage(self.history_service)
        self.settings_page = SettingsPage(self.settings)
        for page in (self.dashboard_page, self.download_page, self.history_page, self.settings_page):
            self.stack.addWidget(page)

        layout.addWidget(self.sidebar)
        layout.addWidget(self.stack, 1)
        self.setCentralWidget(central)
        self.statusBar().showMessage("Prêt — téléchargez uniquement les contenus que vous êtes autorisé à utiliser.")

    def _connect(self) -> None:
        # Sidebar → animated navigation (setCurrentIndex + fade-in of the
        # new page). Also fires _on_navigated for page-specific refreshes.
        self.sidebar.navigated.connect(self._navigate_to)
        self.sidebar.navigated.connect(self._on_navigated)

        self.dashboard_page.navigate_download.connect(lambda: self._go_to(1))
        self.dashboard_page.navigate_history.connect(lambda: self._go_to(2))
        self.dashboard_page.navigate_settings.connect(lambda: self._go_to(3))
        self.dashboard_page.redownload_requested.connect(self._redownload)
        self.dashboard_page.delete_entry_requested.connect(self._delete_history_entry)
        self.dashboard_page.open_folder_requested.connect(self._open_history_folder)
        self.dashboard_page.copy_url_requested.connect(self._copy_url_to_clipboard)
        self.dashboard_page.wrapped_requested.connect(self.open_wrapped)

        self.download_page.analyze_requested.connect(self.metadata.analyze)
        self.download_page.job_ready.connect(self._on_job_ready)
        self.download_page.options_remembered.connect(lambda: self.settings_service.save(self.settings))
        self.download_page.start_queue_requested.connect(self.manager.start_available)
        self.download_page.error.connect(self._error)
        self.download_page.destination_changed.connect(self._destination_changed)
        self.download_page.cancel_requested.connect(self.manager.cancel)
        self.download_page.retry_requested.connect(self.manager.retry)
        self.download_page.open_requested.connect(self._open_target)
        self.download_page.play_requested.connect(self._play_job)
        self.download_page.error_details_requested.connect(self._show_error_details)

        self.metadata.succeeded.connect(self._metadata_ready)
        self.metadata.failed.connect(self._error)
        self.metadata.busy_changed.connect(self.download_page.set_busy)

        self.manager.job_updated.connect(self._job_updated)
        self.manager.job_finished.connect(self._job_finished)
        self.manager.job_output.connect(self._log_output)

        self.settings_page.saved.connect(self._settings_saved)
        self.settings_page.update_ytdlp_requested.connect(self._update_ytdlp)
        self.settings_page.check_updates_requested.connect(lambda: self._check_updates(silent=False))
        self.settings_page.report_requested.connect(self._report_problem)
        self.settings_page.about_requested.connect(self._show_about)
        self.history_page.redownload_requested.connect(self._redownload)
        self.history_page.play_requested.connect(lambda path: self._play_file(path))
        self.history_page.entry_details_requested.connect(self._show_history_error_details)

        self.notifications.activated.connect(self._raise_window)

        app = QApplication.instance()
        if isinstance(app, QApplication):
            app.styleHints().colorSchemeChanged.connect(self._on_color_scheme)

    def _shortcuts(self) -> None:
        shortcuts = {
            # 3 = Paramètres, décalé de 1 depuis l'ajout de la page Accueil.
            "Ctrl+,": lambda: self._go_to(3),
            "Ctrl+O": self.download_page.browse_button.animateClick,
            "Ctrl+Return": self.download_page.download_button.animateClick,
            "Ctrl+L": self.download_page.toggle_logs,
        }
        for sequence, handler in shortcuts.items():
            action = QAction(self)
            action.setShortcut(QKeySequence(sequence))
            action.triggered.connect(handler)
            self.addAction(action)

    def _go_to(self, index: int) -> None:
        self._navigate_to(index)
        self.sidebar.set_current(index)
        self._on_navigated(index)

    def _navigate_to(self, index: int) -> None:
        """Swap to page `index` with a short fade-in on the incoming widget.

        Uses a QGraphicsOpacityEffect scoped to the target widget rather
        than animating the whole stack : cheaper, and the finished handler
        clears the effect so it doesn't linger on complex child paints.
        """
        widget = self.stack.widget(index)
        self.stack.setCurrentIndex(index)
        if widget is None:
            return
        effect = QGraphicsOpacityEffect(widget)
        effect.setOpacity(0.0)
        widget.setGraphicsEffect(effect)
        animation = QPropertyAnimation(effect, b"opacity", widget)
        animation.setDuration(160)
        animation.setStartValue(0.0)
        animation.setEndValue(1.0)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        animation.finished.connect(lambda w=widget: w.setGraphicsEffect(None))
        # Keep a reference so Qt doesn't garbage-collect it mid-animation.
        self._page_fade = animation
        animation.start()

    def _on_navigated(self, index: int) -> None:
        # Only the dashboard needs re-computing on nav — other pages hold
        # widgets that are already live-updated by their own signals.
        if index == 0:
            self.dashboard_page.refresh()

    # ---- metadata / thumbnail ---------------------------------------------
    def _metadata_ready(self, media: MediaInfo) -> None:
        if not self.download_page.set_media(media):
            return  # résultat périmé : ni miniature, ni annulation de celle en cours
        # Chaque analyse invalide les réponses de miniature encore en vol.
        self._thumbnail_generation += 1
        # The thumbnail URL comes from external metadata: only fetch over http(s)
        # (never file://, data:, or other schemes).
        candidates = [
            url for url in (media.thumbnail_candidates or [media.thumbnail_url])
            if QUrl(url).scheme().lower() in ("http", "https")
        ]
        self._fetch_thumbnail(media, candidates, self._thumbnail_generation)

    def _fetch_thumbnail(self, media: MediaInfo, candidates: list[str], generation: int) -> None:
        if not candidates:
            return
        url, rest = candidates[0], candidates[1:]
        self._request_thumbnail(url, lambda reply: self._thumbnail_ready(reply, media, url, rest, generation))

    def _request_thumbnail(self, url: str, on_done) -> None:
        reply = self.network.get(QNetworkRequest(QUrl(url)))
        reply.finished.connect(lambda r=reply: on_done(r))

    def _thumbnail_ready(self, reply: QNetworkReply, media: MediaInfo, url: str, rest: list[str], generation: int) -> None:
        data = reply.readAll()
        reply.deleteLater()
        if generation != self._thumbnail_generation:
            return  # réponse d'une analyse précédente
        pixmap = QPixmap()
        if pixmap.loadFromData(data) and not pixmap.isNull():
            # L'URL qui marche est retenue : le job (historique, Accueil) la reprend.
            media.thumbnail_url = url
            self.download_page.set_thumbnail(pixmap)
        else:
            self._fetch_thumbnail(media, rest, generation)

    # ---- queue persistence -------------------------------------------------
    def _restore_queue(self) -> None:
        pending = {DownloadStatus.QUEUED, DownloadStatus.RUNNING, DownloadStatus.PAUSED}
        for data in self.queue_service.load():
            try:
                job = DownloadJob.from_dict(data)
            except Exception:
                continue
            if job.status not in pending:
                continue
            # A previously running/paused job resumes as queued, progress reset.
            job.status = DownloadStatus.QUEUED
            job.progress = 0.0
            job.speed = job.eta = job.downloaded = job.total = ""
            job.error = ""
            self.manager.jobs.append(job)
            self.download_page.update_job(job)

    def _persist_queue(self) -> None:
        pending = {DownloadStatus.QUEUED, DownloadStatus.RUNNING, DownloadStatus.PAUSED}
        self.queue_service.save([job for job in self.manager.jobs if job.status in pending])

    # ---- queue / jobs ------------------------------------------------------
    def _on_job_ready(self, job: DownloadJob, start: bool) -> None:
        self.manager.enqueue(job, start)
        self.settings_service.save(self.settings)
        self._persist_queue()

    def _redownload(self, entry: dict) -> None:
        url = entry.get("url", "")
        if not url:
            self._error("Cette entrée d’historique ne contient pas d’URL.")
            return
        job = DownloadJob(
            url=url,
            title=entry.get("title", url),
            mode=entry.get("mode", "video"),
            quality=entry.get("quality", "auto"),
            output_format=entry.get("output_format", "mp4"),
            destination=entry.get("destination") or self.settings.last_download_directory,
            filename_template=entry.get("filename_template", self.settings.filename_template),
            video_codec=entry.get("video_codec", "auto"),
            audio_bitrate=str(entry.get("audio_bitrate", "320")),
            subtitles=bool(entry.get("subtitles", False)),
            embed_metadata=bool(entry.get("embed_metadata", True)),
            embed_thumbnail=bool(entry.get("embed_thumbnail", True)),
            playlist=bool(entry.get("playlist", False)),
            # Réglage actuel, pas celui de l’époque : « décochez l’archive » doit marcher.
            use_archive=self.settings.use_download_archive,
            thumbnail_url=str(entry.get("thumbnail_url", "")),
            section_start=int(entry.get("section_start") or 0),
            section_end=int(entry.get("section_end") or 0),
            conversion=str(entry.get("conversion") or ""),
        )
        self.manager.enqueue(job, True)
        self._persist_queue()
        self._go_to(1)
        self._update_stats()

    def _log_output(self, line: str) -> None:
        """Consigner une ligne de yt-dlp, secrets masqués.

        Le fichier de session est ce que « Signaler un problème » joint à un
        ticket public : les URL signées y passent donc par redact_secrets.
        """
        clean = redact_secrets(line)
        logging.info("yt-dlp: %s", clean)
        self.download_page.write_log(clean)

    def _job_updated(self, job: DownloadJob) -> None:
        self.download_page.update_job(job)
        self._update_stats()

    def _job_finished(self, job: DownloadJob) -> None:
        entry = job.to_dict()
        self.history_service.add(entry, self.settings.history_limit)
        # Compteurs annuels jamais tronqués (futur Wrapped 2027). Capture
        # invisible : une panne ici ne doit jamais gêner la fin de tâche.
        try:
            self.year_stats_service.record(entry)
        except Exception:
            logging.getLogger(__name__).exception("Statistiques annuelles : enregistrement ignoré")
        self.history_page.refresh()
        # KPI (aujourd'hui, taux de succès, dernières entrées) reflètent
        # l'historique — sans ce refresh ils resteraient figés jusqu'à la
        # prochaine ouverture manuelle de la page Accueil.
        self.dashboard_page.refresh()
        self._persist_queue()
        self.statusBar().showMessage(f"{job.title} : {status_label(job.status, job.already_archived)}", 8000)
        if job.already_archived:
            self.notifications.notify(ARCHIVED_LABEL, f"{job.title}\n{ARCHIVED_DETAILS}", success=True)
        elif job.status == DownloadStatus.COMPLETED:
            self.notifications.notify("Téléchargement terminé", job.title, success=True)
        elif job.status == DownloadStatus.FAILED:
            self.notifications.notify("Téléchargement échoué", job.title, success=False)

    def _update_stats(self) -> None:
        queued = sum(job.status == DownloadStatus.QUEUED for job in self.manager.jobs)
        active = len(self.manager.runners)
        total = len(self.manager.jobs)
        self.download_page.set_queue_stats(total, active, queued, self.manager.maximum)
        if self.taskbar is not None:
            running = [job.progress for job in self.manager.jobs if job.status == DownloadStatus.RUNNING]
            if running:
                self.taskbar.set_progress(average_progress(running))
            else:
                self.taskbar.clear()

    # ---- destinations ------------------------------------------------------
    def _destination_changed(self, value: str) -> None:
        self.settings.last_download_directory = value
        self.settings_service.save(self.settings)

    def _play_job(self, job_id: str) -> None:
        job = self.manager.find(job_id)
        self._play_file(DiskService.resolve_media_path(job.final_path, job.destination) or "", job.title)

    def _play_file(self, path: str, title: str = "") -> None:
        if not path or not Path(path).is_file():
            self._error("Fichier introuvable pour la lecture.")
            return
        from app.ui.player_dialog import PlayerDialog

        # Keep a reference so the non-modal dialog is not garbage-collected.
        self._player = PlayerDialog(path, title, self)
        self._player.show()
        self._player.raise_()
        self._player.activateWindow()

    def _open_target(self, job_id: str) -> None:
        if job_id:
            job = self.manager.find(job_id)
            if ExplorerService.reveal(job.final_path, job.destination):
                return
            target = job.destination
        else:
            target = self.download_page.destination.text()
        try:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(DiskService.validate_destination(target))))
        except Exception as error:
            self._error(str(error))

    def _show_error_details(self, job_id: str) -> None:
        job = next((item for item in self.manager.jobs if item.id == job_id), None)
        if not job:
            return
        ErrorDialog(job.title, job.error, job.error_hint, job.error_output, self).exec()

    # ---- dashboard kebab -------------------------------------------------
    def _delete_history_entry(self, entry_id: str) -> None:
        if not entry_id:
            return
        self.history_service.remove(entry_id)
        self.history_page.refresh()
        self.dashboard_page.refresh()

    def _open_history_folder(self, entry: dict) -> None:
        ExplorerService.reveal(str(entry.get("final_path") or ""), str(entry.get("destination") or ""))

    def _copy_url_to_clipboard(self, url: str) -> None:
        if not url:
            return
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(url)
        self.statusBar().showMessage("URL copiée dans le presse-papier.", 3000)

    def _show_history_error_details(self, entry: dict) -> None:
        ErrorDialog(
            str(entry.get("title", "")),
            str(entry.get("error", "")),
            str(entry.get("error_hint", "")),
            str(entry.get("error_output", "")),
            self,
        ).exec()

    # ---- settings ----------------------------------------------------------
    def _settings_saved(self) -> None:
        try:
            validate_output_template(self.settings.filename_template)
        except ValueError as error:
            self._error(str(error))
            return
        self.settings_service.save(self.settings)
        self.manager.maximum = self.settings.parallel_downloads
        self.notifications.enabled = self.settings.notifications
        apply_theme(cast(QApplication, QApplication.instance()), self.settings.theme)
        self.manager.start_available()
        self.download_page.refresh_settings()
        # Le prénom paramétré alimente la salutation du dashboard : sans
        # refresh, la modification n'est visible qu'au prochain aller-retour.
        self.dashboard_page.refresh()
        self._update_stats()
        self.statusBar().showMessage("Paramètres enregistrés.", 4000)

    def _on_color_scheme(self, *_args) -> None:
        if self.settings.theme == "system":
            apply_theme(cast(QApplication, QApplication.instance()), "system")

    # ---- misc --------------------------------------------------------------
    def _icon(self) -> QIcon:
        icon = app_icon_path()
        return QIcon(str(icon if icon.exists() else logo_path()))

    def _raise_window(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _refresh_binary_status(self) -> None:
        missing = self.binaries.missing()
        if missing:
            text = "Composants manquants : " + ", ".join(missing)
            self.sidebar.set_status(text, "missing")
            self.settings_page.set_component_status(text + ". Ils seront téléchargés au démarrage.")
            self.statusBar().showMessage(text + ".")
        else:
            self.sidebar.set_status("Composants prêts", "ok")
            self.settings_page.set_component_status("yt-dlp, FFmpeg et deno sont installés et prêts.")
        self._refresh_component_versions()

    def _refresh_component_versions(self) -> None:
        """Interroge chaque binaire local et affiche sa version dans la page
        Paramètres → Composants. Les probes sont rapides (< 1s pour les trois)
        mais on les groupe ici pour éviter de bloquer le démarrage."""
        from app.exceptions import BinaryNotFoundError
        from app.services.bootstrap_service import (
            read_deno_version,
            read_ffmpeg_version,
            read_ytdlp_version,
        )

        probes = {
            "yt-dlp": read_ytdlp_version,
            "ffmpeg": read_ffmpeg_version,
            "deno": read_deno_version,
        }
        versions: dict[str, str] = {}
        for name, reader in probes.items():
            try:
                path = self.binaries.locate(name)
            except BinaryNotFoundError:
                versions[name] = ""
                continue
            versions[name] = reader(path)
        self.settings_page.set_component_versions(versions)

    def _maybe_show_onboarding(self) -> None:
        """Petit dialogue « apprenons à nous connaître » au premier lancement.

        Ne réapparaît jamais après (onboarding_completed=True est écrit dès
        que la modale se ferme, que l'utilisateur ait tapé quelque chose ou
        cliqué « Plus tard »)."""
        if self.settings.onboarding_completed:
            self._after_welcome(first_install=False)
            return
        # Sans historique, c'est une vraie première installation ; un ancien
        # utilisateur (avant la 1.2.0) a déjà des téléchargements.
        first_install = not self.history_service.load()
        from app.ui.onboarding_dialog import OnboardingDialog

        dialog = OnboardingDialog(self.settings.display_name, self)
        if dialog.exec() == dialog.DialogCode.Accepted:
            self.settings.display_name = dialog.chosen_name()
        self.settings.onboarding_completed = True
        self.settings_service.save(self.settings)
        self.dashboard_page.refresh()
        self._after_welcome(first_install)

    def _after_welcome(self, first_install: bool) -> None:
        """Après l'accueil : le Wrapped s'il est dû, sinon le « Quoi de neuf »."""
        try:
            wrapped_shown = bool(self._maybe_show_wrapped())
            self._maybe_show_whats_new(first_install, wrapped_shown)
        finally:
            self._startup_dialogs_done = True
            self._show_pending_update()

    def _maybe_show_whats_new(self, first_install: bool, wrapped_shown: bool) -> None:
        """Nouveautés de la version installée, une seule fois par version."""
        try:
            notes = load_section(__version__)
            if notes and should_show_whats_new(
                self.settings.last_seen_version, __version__, notes,
                first_install=first_install, wrapped_shown=wrapped_shown,
            ):
                from app.ui.whats_new_dialog import WhatsNewDialog

                dialog = WhatsNewDialog(__version__, notes, self)
                dialog.exec()
                dialog.deleteLater()
        except Exception:  # comme le Wrapped : jamais bloquant au démarrage
            logging.getLogger(__name__).exception("Quoi de neuf : affichage échoué")
        if self.settings.last_seen_version != __version__:
            self.settings.last_seen_version = __version__
            self.settings_service.save(self.settings)

    def _today(self) -> date:
        return date.today()

    def _maybe_show_wrapped(self) -> bool:
        """Ouvre le Wrapped 2026 tout seul, une fois par type de build ; True s'il s'est ouvert."""
        try:
            stats = compute_wrapped(self.history_service.load(), self.settings.history_limit)
            if should_auto_show(stats, self.settings, self._today(), __version__):
                self.open_wrapped()
                return True
        except Exception:  # un Wrapped en échec ne doit jamais bloquer le démarrage
            logging.getLogger(__name__).exception("Wrapped 2026 : affichage automatique échoué")
        return False

    def open_wrapped(self) -> None:
        """Ouvre le Wrapped ; « déjà vu » est enregistré quelle que soit la fermeture."""
        from app.ui.wrapped_dialog import WrappedDialog

        stats = compute_wrapped(self.history_service.load(), self.settings.history_limit)
        dialog = WrappedDialog(stats, self.settings.display_name, self)
        dialog.exec()
        dialog.deleteLater()
        mark_seen(self.settings, __version__)
        self.settings_service.save(self.settings)

    def _maybe_auto_update(self) -> None:
        if not self.settings.auto_update_ytdlp:
            self.settings_page.set_last_update_check(
                "Auto-update yt-dlp désactivé — vous pouvez l'activer dans « Composants »."
            )
            return
        if "yt-dlp" in self.binaries.missing():
            # Première install : la FirstRunDialog va s'en occuper, pas la peine
            # de superposer un check réseau.
            return
        # Silent at startup: an offline machine (or GitHub 5xx) must NOT
        # greet the user with a modal warning on every launch. Manual
        # clicks in the Settings page keep the modal.
        self._update_ytdlp(silent=True)

    def _check_updates(self, silent: bool) -> None:
        self._update_silent = silent
        if not silent:
            self.settings_page.set_check_enabled(False)
            self.settings_page.set_update_status("Recherche en cours…")
        worker = UpdateCheckWorker()
        # Bound method (not a lambda) so the slot is queued to the GUI thread;
        # otherwise the dialog would be created in the worker thread and freeze.
        worker.finished.connect(self._on_update_checked)
        self._update_check_worker = worker
        self._update_check_thread = start_worker(self, worker)

    def _on_update_checked(self, releases: object, error: str) -> None:
        silent = getattr(self, "_update_silent", True)
        self.settings_page.set_check_enabled(True)
        if error or not isinstance(releases, list):
            if not silent:
                self.settings_page.set_update_status("Vérification impossible. Réessayez plus tard.")
            return
        target = choose_update(self.settings.update_channel, __version__, releases)
        if target:
            verb = "Retour à la version stable" if target.get("return_to_stable") else "Nouvelle version"
            self.settings_page.set_update_status(f"{verb} : {target['version']}")
            if silent:
                self._pending_update = target
                self._show_pending_update()
            else:
                UpdateDialog(target, self).exec()
        elif not silent:
            self.settings_page.set_update_status(f"Grabzdia est à jour (version {__version__}).")

    def _show_pending_update(self) -> None:
        """Propose la mise à jour trouvée en silence, dès qu'aucune autre
        fenêtre modale n'est ouverte (sinon on réessaie un peu plus tard)."""
        if self._pending_update is None or not self._startup_dialogs_done:
            return
        if QApplication.activeModalWidget() is not None:
            QTimer.singleShot(1000, self._show_pending_update)
            return
        target, self._pending_update = self._pending_update, None
        UpdateDialog(target, self).exec()

    def _update_ytdlp(self, silent: bool = False) -> None:
        self._ytdlp_update_silent = silent
        self.settings_page.set_update_enabled(False)
        worker = BootstrapWorker([COMPONENTS["yt-dlp"]])
        # Bound methods so GUI updates run on the GUI thread (queued connection).
        worker.progress.connect(self._ytdlp_progress)
        worker.finished.connect(self._ytdlp_updated)
        self._update_worker = worker
        self._update_thread = start_worker(self, worker)

    def _ytdlp_progress(self, percent: int) -> None:
        self.settings_page.set_component_status(f"Téléchargement de yt-dlp… {percent} %")

    def _ytdlp_updated(self, success: bool, message: str) -> None:
        silent = getattr(self, "_ytdlp_update_silent", False)
        self.settings_page.set_update_enabled(True)
        when = datetime.now().strftime("%d/%m/%Y %H:%M")
        if success:
            self._refresh_binary_status()
            self.settings_page.set_last_update_check(f"Dernière vérification : {when} — à jour.")
            self.statusBar().showMessage("yt-dlp mis à jour.", 6000)
        else:
            self.settings_page.set_component_status(message)
            self.settings_page.set_last_update_check(f"Dernière vérification : {when} — {message}")
            if not silent:
                self._error(message)

    def _show_about(self) -> None:
        from app.ui.about_dialog import AboutDialog

        AboutDialog(self).exec()

    def _report_problem(self) -> None:
        import tempfile

        from app.services.report_service import build_report, issue_url, recent_log_excerpt

        downloads = Path.home() / "Downloads"
        target_dir = downloads if downloads.is_dir() else Path(tempfile.gettempdir())
        try:
            zip_path = build_report(target_dir)
        except Exception as error:
            self._error(f"Impossible de créer le rapport : {error}")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(zip_path.parent)))
        QDesktopServices.openUrl(QUrl(issue_url(recent_log_excerpt())))
        self.statusBar().showMessage(f"Rapport créé : {zip_path.name}. Joignez-le au ticket GitHub.", 12000)

    def _error(self, message: str) -> None:
        QMessageBox.warning(self, "Grabzdia", message)
        self.download_page.write_log(message)

    # ---- drag & drop -------------------------------------------------------
    def dragEnterEvent(self, event) -> None:
        data = event.mimeData()
        if data.hasUrls() or data.hasText():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        data = event.mimeData()
        if data.hasUrls():
            urls: list[str] = []
            for candidate in data.urls():
                local = candidate.toLocalFile()
                # Un fichier .txt lâché sur la fenêtre est traité comme une
                # « liste de liens » : on lit son contenu, une URL par ligne,
                # et on ignore les lignes vides ainsi que les commentaires (#).
                if local and Path(local).is_file() and Path(local).suffix.lower() == ".txt":
                    urls.extend(_read_url_list_from_txt(Path(local)))
                else:
                    urls.append(candidate.toString().strip())
        else:
            urls = [line.strip() for line in data.text().splitlines()]
        urls = [url for url in urls if url]
        if not urls:
            return
        self._go_to(1)
        if len(urls) == 1:
            self.download_page.load_url(urls[0])
        else:
            self.download_page.enqueue_batch(urls)
        event.acceptProposedAction()

    def closeEvent(self, event) -> None:
        self.metadata.cancel()
        self.manager.shutdown()
        self.notifications.shutdown()
        if self.taskbar is not None:
            self.taskbar.clear()
        self._persist_queue()
        self.settings_service.save(self.settings)
        event.accept()
