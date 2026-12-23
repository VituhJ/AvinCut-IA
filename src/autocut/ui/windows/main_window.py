import logging
import threading
from pathlib import Path

import numpy as np
from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QKeySequence, QPixmap
from PySide6.QtWidgets import (QApplication, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QMainWindow, QProgressBar, QSlider, QSplitter,
                               QStackedWidget, QVBoxLayout, QWidget)

from ... import APP_NAME
from ...domain import edit_plan as ep
from ...domain.edit_plan import EditPlan, Timeline
from ...domain.entitlements import BetaEntitlements
from ...domain.presets import EditSettings
from ...domain.project import Project
from ...errors import AutocutError
from ...infrastructure import database
from ...services import cache, media_prepare, model_manager, project_store, vad_service
from ...services.audio_processing import master_gain
from ...services.media_probe import probe
from ...services.preview_engine import identity_plan
from ..player import PlaybackEngine, PlayerView
from ..theme import theme as T
from ..timeline.timeline_view import TimelineView, fmt
from ..widgets.controls import Segmented, button, label, tool
from ..widgets.inspector import Inspector
from ..widgets.left_panel import LeftPanel
from ..worker_client import Job, WorkerClient
from .dialogs import ExportDialog, ModelDialog, PreferencesDialog, ResultDialog, ask, error
from .start_page import StartPage

log = logging.getLogger("autocut.ui")
VIDEO_FILTER = "Vídeos (*.mp4 *.mov *.mkv *.webm *.m4v *.avi *.ts *.mts *.wmv *.flv);;Todos os arquivos (*)"
PROJECT_FILTER = "Projeto AutoCut (*.autocut)"


class Bridge(QObject):
    """Leva resultados de threads auxiliares de volta à interface."""
    call = Signal(object)

    def __init__(self):
        super().__init__()
        self.call.connect(lambda f: f())

    def run(self, work, done):
        def go():
            try:
                r, e = work(), None
            except Exception as x:  # noqa: BLE001
                r, e = None, x
                if not isinstance(x, AutocutError):
                    log.exception("tarefa auxiliar")
            self.call.emit(lambda: done(r, e))
        threading.Thread(target=go, daemon=True).start()


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(T.app_icon())
        self.setAcceptDrops(True)
        self.setMinimumSize(1080, 640)
        self.project: Project | None = None
        self.path: Path | None = None
        self.dirty = False
        self.undo_stack: list[tuple] = []
        self.redo_stack: list[tuple] = []
        self.pos = 0
        self.original = False
        self.features = BetaEntitlements()
        self.bridge = Bridge()
        self.worker = WorkerClient(self)
        self.engine = PlaybackEngine(self)
        self.stack = QStackedWidget()
        self.setCentralWidget(self.stack)
        self.start = StartPage()
        self.start.new.connect(self.new_project)
        self.start.open.connect(self.open_project)
        self.start.open_path.connect(self.open_path)
        self.start.prefs.connect(self.preferences)
        self.stack.addWidget(self.start)
        self.stack.addWidget(self._workspace())
        self._actions()
        self.engine.frame.connect(self._frame)
        self.engine.playing_changed.connect(self._playing)
        self.engine.failed.connect(lambda m: self.view.set_message(m))
        self.engine.start()
        self.worker.progress.connect(self._progress)
        self.worker.started.connect(self._job_started)
        self.worker.finished.connect(self._job_finished)
        self.tick = QTimer(self, interval=500, timeout=self._elapsed)
        self.autosave = QTimer(self, singleShot=True, interval=1500, timeout=self._autosave)

    # ================= construção =================
    def _workspace(self) -> QWidget:
        w = QWidget()
        w.setObjectName("root")
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        # barra superior
        top = QWidget()
        top.setObjectName("topbar")
        top.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        t = QHBoxLayout(top)
        t.setContentsMargins(10, 6, 12, 6)
        t.setSpacing(6)
        t.addWidget(tool("home", "Tela inicial", self.go_home))
        self.name = QLineEdit()
        self.name.setObjectName("projectName")
        self.name.setAccessibleName("Nome do projeto")
        self.name.setMaximumWidth(260)
        self.name.editingFinished.connect(self._rename)
        t.addWidget(self.name)
        self.saved = label("", "dim")
        t.addWidget(self.saved)
        t.addStretch(1)
        self.b_undo = tool("undo", "Desfazer (Ctrl+Z)", self.undo)
        self.b_redo = tool("redo", "Refazer (Ctrl+Y)", self.redo)
        t.addWidget(self.b_undo)
        t.addWidget(self.b_redo)
        t.addWidget(tool("save", "Salvar projeto (Ctrl+S)", self.save))
        t.addWidget(tool("gear", "Preferências", self.preferences))
        t.addSpacing(6)
        self.b_export = button("Exportar", self.export, icon="export")
        self.b_export.setToolTip("Exportar vídeo (Ctrl+Shift+E)")
        t.addWidget(self.b_export)
        lay.addWidget(top)
        # centro
        self.left = LeftPanel()
        self.left.edit_clicked.connect(self.auto_edit)
        self.left.settings_changed.connect(self._settings_changed)
        self.left.plan_chosen.connect(self.choose_plan)
        self.left.clip_status.connect(self.clip_status)
        self.left.replace_media.connect(self.replace_media)
        mid = QWidget()
        m = QVBoxLayout(mid)
        m.setContentsMargins(0, 0, 0, 0)
        m.setSpacing(0)
        self.view = PlayerView()
        self.view.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.view.clicked.connect(self.toggle_play)
        m.addWidget(self.view, 1)
        bar = QWidget()
        bar.setObjectName("panel")
        bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        b = QHBoxLayout(bar)
        b.setContentsMargins(10, 5, 10, 5)
        self.mode = Segmented([(False, "Editado"), (True, "Original")], False)
        self.mode.changed.connect(self.set_original)
        self.mode.setFixedWidth(170)
        b.addWidget(self.mode)
        b.addStretch(1)
        b.addWidget(tool("prev", "Corte anterior (↑)", lambda: self.jump(-1)))
        self.b_play = tool("play", "Reproduzir ou pausar (espaço)", self.toggle_play)
        b.addWidget(self.b_play)
        b.addWidget(tool("next", "Próximo corte (↓)", lambda: self.jump(1)))
        self.time = QLabel("0:00,0 / 0:00,0")
        self.time.setMinimumWidth(130)
        b.addWidget(self.time)
        b.addStretch(1)
        self.format = label("", "dim")
        b.addWidget(self.format)
        self.b_mute = tool("volume", "Ligar ou desligar o som da prévia (M)", self.toggle_mute)
        b.addWidget(self.b_mute)
        self.vol = QSlider(Qt.Orientation.Horizontal)
        self.vol.setRange(0, 100)
        self.vol.setFixedWidth(76)
        self.vol.setAccessibleName("Volume da prévia")
        self.vol.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.vol.valueChanged.connect(self._volume)
        self.vol.setValue(database.get_setting("volume", 80))
        b.addWidget(self.vol)
        m.addWidget(bar)
        self.insp = Inspector()
        self.insp.apply.connect(self.edit)
        self.insp.caption_time.connect(self._caption_moved)
        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.split.setHandleWidth(1)
        self.split.setChildrenCollapsible(False)
        for x, lo in ((self.left, 264), (mid, 420), (self.insp, 250)):
            x.setMinimumWidth(lo)
            self.split.addWidget(x)
        self.split.setStretchFactor(1, 1)
        self.split.setSizes([286, 800, 270])
        lay.addWidget(self.split, 1)
        # ferramentas da timeline
        tb = QWidget()
        tb.setObjectName("status")
        tb.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        h = QHBoxLayout(tb)
        h.setContentsMargins(10, 4, 12, 2)
        h.setSpacing(4)
        self.b_split = tool("split", "Dividir no cursor (S)", self.split_here)
        self.b_del = tool("trash", "Remover o trecho ou a legenda selecionada (Delete)", self.delete_selected)
        self.b_join = tool("join", "Desfazer o corte depois deste trecho e devolver a parte removida (J)", self.join)
        for x in (self.b_split, self.b_del, self.b_join):
            h.addWidget(x)
        self.sel_text = label("", "dim")
        h.addSpacing(8)
        h.addWidget(self.sel_text)
        h.addStretch(1)
        h.addWidget(label("Zoom", "dim"))
        self.zoom = QSlider(Qt.Orientation.Horizontal)
        self.zoom.setRange(0, 100)
        self.zoom.setFixedWidth(120)
        self.zoom.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.zoom.setAccessibleName("Zoom da linha do tempo")
        self.zoom.setToolTip("Zoom da linha do tempo (Ctrl + roda do mouse)")
        self.zoom.valueChanged.connect(lambda v: self.tlv.set_zoom(v / 100))
        h.addWidget(self.zoom)
        lay.addWidget(tb)
        self.tlv = TimelineView()
        self.tlv.seek.connect(self.seek)
        self.tlv.segment_selected.connect(self._select_segment)
        self.tlv.caption_selected.connect(self._select_caption)
        self.tlv.trim.connect(lambda i, a, b_: self.edit("Ajustar trecho", lambda p: ep.trim_segment(p, i, a, b_, self.project.media.duration_ms)))
        self.tlv.caption_moved.connect(self._caption_moved)
        self.tlv.zoom_changed.connect(self._zoomed)
        lay.addWidget(self.tlv)
        # status
        st = QWidget()
        st.setObjectName("status")
        st.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        s = QHBoxLayout(st)
        s.setContentsMargins(12, 4, 12, 4)
        self.s_label = label("Pronto", "dim")
        self.s_bar = QProgressBar()
        self.s_bar.setTextVisible(False)
        self.s_bar.setRange(0, 1000)
        self.s_bar.setFixedWidth(260)
        self.s_bar.setAccessibleName("Progresso")
        self.s_time = label("", "dim")
        self.s_cancel = button("Cancelar", self.cancel_job)
        self.s_cancel.setStyleSheet("padding: 2px 10px;")
        s.addWidget(self.s_label, 1)
        s.addWidget(self.s_time)
        s.addWidget(self.s_bar)
        s.addWidget(self.s_cancel)
        st.setFixedHeight(34)
        for x in (self.s_bar, self.s_cancel, self.s_time):
            x.setVisible(False)
        lay.addWidget(st)
        return w

    def _actions(self):
        for keys, fn in (("Ctrl+N", self.new_project), ("Ctrl+O", self.open_project), ("Ctrl+S", self.save), ("Ctrl+Shift+S", self.save_as),
                         ("Ctrl+Z", self.undo), ("Ctrl+Y", self.redo), ("Ctrl+Shift+Z", self.redo), ("Ctrl+E", self.auto_edit),
                         ("Ctrl+Shift+E", self.export)):
            a = QAction(self)
            a.setShortcut(QKeySequence(keys))
            a.triggered.connect(lambda _=False, f=fn: f())
            self.addAction(a)

    def keyPressEvent(self, e):
        if self.stack.currentIndex() == 0 or not self.project:
            return super().keyPressEvent(e)
        k, K = e.key(), Qt.Key
        step = 1000 if e.modifiers() & Qt.KeyboardModifier.ShiftModifier else None
        tl = self._tl()
        one = max(1, round(1000 / tl.fps)) if tl else 33
        fn = {K.Key_Space: self.toggle_play, K.Key_S: self.split_here, K.Key_Delete: self.delete_selected, K.Key_J: self.join,
              K.Key_M: self.toggle_mute, K.Key_Up: lambda: self.jump(-1), K.Key_Down: lambda: self.jump(1),
              K.Key_Left: lambda: self.seek(self.pos - (step or one)), K.Key_Right: lambda: self.seek(self.pos + (step or one)),
              K.Key_Home: lambda: self.seek(0), K.Key_End: lambda: self.seek(tl.duration if tl else 0)}.get(k)
        if fn and not e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            fn()
        else:
            super().keyPressEvent(e)

    # ================= projeto =================
    def _confirm_leave(self) -> bool:
        if self.worker.busy and self.worker.kind() in ("edit", "export"):
            if ask(self, "Há um trabalho em andamento", "Sair agora cancela a edição ou exportação atual.", "Cancelar trabalho e sair", "Continuar aqui") != "yes":
                return False
            self.worker.cancel()
        if self.project and self.dirty:
            r = ask(self, "Salvar as alterações?", f"O projeto “{self.project.name}” tem alterações não salvas.", "Salvar", "Voltar", "Não salvar")
            if r == "no" or r == "yes" and not self.save():
                return False
        return True

    def _drop_project(self):
        self.engine.load(None, None, 0, 0)
        if self.project:
            self.autosave.stop()
            database.close_session(self.project.id)
            project_store.autosave_path(self.project).unlink(missing_ok=True)
        self.project, self.path, self.dirty = None, None, False
        self.undo_stack.clear()
        self.redo_stack.clear()

    def go_home(self):
        if self._confirm_leave():
            self._drop_project()
            self.start.refresh()
            self.stack.setCurrentIndex(0)

    def new_project(self):
        f, _ = QFileDialog.getOpenFileName(self, "Escolher vídeo", database.get_setting("import_dir", str(Path.home() / "Videos")), VIDEO_FILTER)
        if f:
            self.import_video(f)

    def import_video(self, f: str):
        if not self._confirm_leave():
            return
        database.set_setting("import_dir", str(Path(f).parent))
        QApplication.setOverrideCursor(Qt.CursorShape.BusyCursor)

        def done(m, e):
            QApplication.restoreOverrideCursor()
            if e:
                return error(self, getattr(e, "message", "Não foi possível abrir este vídeo."), getattr(e, "detail", repr(e)))
            self._drop_project()
            st = EditSettings(performance=database.get_setting("performance", "equilibrado"), model=database.get_setting("model", "small"))
            self._open(Project(Path(f).stem, m, st), None, True)
        self.bridge.run(lambda: probe(f), done)

    def replace_media(self):
        f, _ = QFileDialog.getOpenFileName(self, "Escolher vídeo", database.get_setting("import_dir", ""), VIDEO_FILTER)
        if f:
            self.import_video(f)

    def open_project(self):
        f, _ = QFileDialog.getOpenFileName(self, "Abrir projeto", database.get_setting("project_dir", str(Path.home() / "Documents")), PROJECT_FILTER)
        if f:
            self.open_path(f)

    def open_path(self, f: str):
        if not self._confirm_leave():
            return
        try:
            pr = project_store.load(Path(f))
        except AutocutError as e:
            if not Path(f).exists():
                database.remove_recent(f)
                self.start.refresh()
            return error(self, e.message, e.detail)
        self._drop_project()
        self._open(pr, Path(f), False)

    def _open(self, pr: Project, path: Path | None, dirty: bool):
        if pr.media and not Path(pr.media.path).exists():
            r = ask(self, "O vídeo original não foi encontrado", f"Ele estava em:\n{pr.media.path}", "Localizar…", "Abrir mesmo assim")
            if r == "yes":
                f, _ = QFileDialog.getOpenFileName(self, "Localizar o vídeo original", str(Path(pr.media.path).parent), VIDEO_FILTER)
                if f:
                    try:
                        m = probe(f)
                        if m.identity == pr.media.identity:
                            pr.media = m
                            dirty = True
                        else:
                            error(self, "Esse arquivo não é o mesmo vídeo usado no projeto.")
                    except AutocutError as e:
                        error(self, e.message, e.detail)
        self.project, self.path, self.dirty = pr, path, dirty
        if path:
            database.add_recent(str(path), pr.name, pr.media.path)
        self.original = not pr.plans
        self.name.setText(pr.name)
        self.left.load(pr.settings)
        self.left.set_media(pr.media)
        self.left.tabs.setCurrentIndex(2 if pr.plans else 0)
        self.tlv.set_media(None, (0, 0, 0, 0), np.zeros(0, np.float32))
        self.view.set_frame(None)
        self.view.set_message("")
        self.stack.setCurrentIndex(1)
        self.view.setFocus()
        self.pos = 0
        self._show_plan(True)
        self._mark(dirty)
        self._load_waveform()
        if not media_prepare.ready(pr.media) and Path(pr.media.path).exists():
            pid = pr.id
            self.worker.submit(Job({"kind": "prepare", "media": pr.media.to_dict()}, lambda _: self._prepared(pid),
                                   lambda m, d: self._prepare_failed(pid, m, d)))

    def _prepared(self, pid: str):
        if self.project and self.project.id == pid:
            self._load_waveform()
            if not self.engine.playing:
                self._reload_player()

    def _prepare_failed(self, pid, m, d):
        if self.project and self.project.id == pid:
            error(self, m, d)

    def _load_waveform(self):
        m, perf = self.project.media, self.project.settings.performance

        def work():
            f = media_prepare.files(m)
            pk = np.zeros(0, np.float32)
            if f["a48"].exists():
                c = f["a48"].with_name("peaks.npy")
                try:
                    pk = np.load(c)
                except (OSError, ValueError):
                    pk = vad_service.peaks(f["a48"])
                    np.save(c, pk)
            return pk, cache.load_stage(m.identity, "visual", perf)

        def done(r, e):
            if e or not self.project or self.project.media.identity != m.identity:
                return
            pk, v = r
            px, info = None, (0, 0, 0, 0)
            f = media_prepare.files(m)["proxy"].with_name("thumbs.jpg")
            if v and f.exists():
                px = QPixmap(str(f))
                info = (v["thumb_every_ms"], *v["thumb_size"], v["thumb_count"])
            self.tlv.set_media(px, info, pk)
        self.bridge.run(work, done)

    def _rename(self):
        n = self.name.text().strip()
        if self.project and n and n != self.project.name:
            self.project.name = n
            self._mark(True)
        self.name.clearFocus()

    def _mark(self, dirty: bool):
        self.dirty = dirty
        self.saved.setText("Não salvo" if dirty else "Salvo" if self.path else "")
        self.setWindowTitle(f"{self.project.name}{' *' if dirty else ''} - {APP_NAME}" if self.project else APP_NAME)
        self.b_undo.setEnabled(bool(self.undo_stack))
        self.b_redo.setEnabled(bool(self.redo_stack))
        if dirty:
            self.autosave.start()

    def _autosave(self):
        if not self.project:
            return
        p = project_store.autosave_path(self.project)
        try:
            project_store.save(self.project, p)
            database.open_session(self.project.id, self.project.name, str(p), str(self.path or ""))
        except (AutocutError, OSError) as e:
            log.error("autosave: %r", e)
            self.s_label.setText("Atenção: o salvamento automático falhou. Verifique o espaço em disco.")

    def save(self) -> bool:
        if not self.project:
            return False
        return self._save_to(self.path) if self.path else self.save_as()

    def save_as(self) -> bool:
        if not self.project:
            return False
        from ...services.render_engine import safe_name
        d = Path(database.get_setting("project_dir", str(Path.home() / "Documents")))
        f, _ = QFileDialog.getSaveFileName(self, "Salvar projeto", str(d / f"{safe_name(self.project.name)}.autocut"), PROJECT_FILTER)
        return bool(f) and self._save_to(Path(f if f.endswith(".autocut") else f + ".autocut"))

    def _save_to(self, p: Path) -> bool:
        try:
            project_store.save(self.project, p)
        except AutocutError as e:
            error(self, e.message, e.detail)
            return False
        self.path = p
        database.set_setting("project_dir", str(p.parent))
        database.add_recent(str(p), self.project.name, self.project.media.path)
        self.autosave.stop()
        database.close_session(self.project.id)
        project_store.autosave_path(self.project).unlink(missing_ok=True)
        self._mark(False)
        return True

    def recover(self):
        """Oferece a última sessão que não foi fechada normalmente."""
        for pid, name, auto, path, _ in database.crashed_sessions():
            if not Path(auto).exists():
                database.close_session(pid)
                continue
            if ask(self, "Recuperar o projeto?", f"O AutoCut foi fechado inesperadamente com “{name}” aberto. As alterações foram guardadas.",
                   "Recuperar", "Descartar") == "yes":
                try:
                    pr = project_store.load(Path(auto))
                    self._open(pr, Path(path) if path else None, True)
                    return
                except AutocutError as e:
                    error(self, e.message, e.detail)
            database.close_session(pid)
            Path(auto).unlink(missing_ok=True)

    # ================= edição automática =================
    def auto_edit(self):
        if not self.project or self.worker.kind() == "edit":
            return
        st = self.project.settings
        st.performance = database.get_setting("performance", "equilibrado")
        if self.undo_stack and ask(self, "Refazer a edição?", "Seus ajustes manuais nos clipes atuais serão substituídos pela nova edição. "
                                   "A análise já feita é reaproveitada.", "Refazer") != "yes":
            return
        if self.project.media.has_audio and st.model != "nenhum" and not model_manager.best_installed(st.model):
            d = ModelDialog(self, "small")
            if not d.exec():
                return
            if d.choice == "sem":
                return self._run_edit(model="nenhum")
            if d.choice == "pasta":
                return self._import_model(self._run_edit)
            return self._download_model(d.model(), self._run_edit)
        self._run_edit()

    def _run_edit(self, model: str = ""):
        pr = self.project
        if not pr:
            return
        settings = pr.settings.to_dict()
        if model:
            settings["model"] = model
        self.engine.set_playing(False)

        def done(res):
            if self.project is not pr:
                return
            pr.plans = [EditPlan.from_dict(p) for p in res["plans"]]
            pr.active = pr.plans[0].id
            pr.report = res["report"]
            self.undo_stack.clear()
            self.redo_stack.clear()
            self.original, self.pos = False, 0
            self.left.tabs.setCurrentIndex(2)
            self._show_plan(True)
            self._mark(True)
            self._load_waveform()
            p = pr.plan()
            self.s_label.setText(f"Edição pronta em {res['report']['seconds']:.0f} s. "
                                 f"{len(pr.plans)} clipe(s); o primeiro foi de {fmt(p.info['original_ms'], False)} para {fmt(p.info['final_ms'], False)}.")
        self.worker.submit(Job({"kind": "edit", "media": pr.media.to_dict(), "settings": settings}, done, lambda m, d: error(self, m, d)))

    def _download_model(self, key: str, then=None):
        def done(_):
            database.set_setting("model", key)
            if self.project:
                self.project.settings.model = key
            self.start.refresh()
            if then:
                then()
        self.worker.submit(Job({"kind": "model", "model": key}, done, lambda m, d: error(self, m, d)))

    def _import_model(self, then=None):
        d = QFileDialog.getExistingDirectory(self, "Pasta com o modelo (model.bin)")
        if not d:
            return

        def done(r):
            database.set_setting("model", r["model"])
            if self.project:
                self.project.settings.model = r["model"]
            self.start.refresh()
            if then:
                then()
        self.worker.submit(Job({"kind": "import_model", "folder": d}, done, lambda m, x: error(self, m, x)))

    def _settings_changed(self):
        if self.project:
            self.project.settings = self.left.st
            self._mark(True)

    # ================= plano =================
    def plan(self) -> EditPlan | None:
        return self.project.plan() if self.project else None

    def shown(self) -> EditPlan | None:
        if not self.project:
            return None
        return identity_plan(self.project.media) if self.original or not self.project.plans else self.plan()

    def _tl(self) -> Timeline | None:
        return self.tlv.tl

    def _show_plan(self, fit: bool = False):
        pr = self.project
        p = self.shown()
        has = bool(pr.plans)
        self.mode.set(self.original)
        self.mode.setEnabled(has)
        self.b_export.setEnabled(has)
        ro = self.original or not has
        self.tlv.set_plan(p, fit, ro)
        self.left.set_plans(pr.plans, pr.plan().id if has else "", pr.report.get("notes", []))
        e = p.export
        self.format.setText(f"{e.width}x{e.height}")
        self._sync()
        self._reload_player()
        for b in (self.b_split, self.b_del, self.b_join):
            b.setEnabled(not ro)

    def _sync(self):
        """Atualiza inspetor e textos conforme a seleção."""
        p, t = None if self.original else self.plan(), self.tlv
        m = self.project.media
        if p:
            if not any(s.id == t.sel_seg for s in p.segments):
                t.sel_seg = ""
            if not any(c.id == t.sel_cap for c in p.captions):
                t.sel_cap = ""
            same = abs(m.width / m.height - p.export.width / p.export.height) < 0.02 * p.export.width / p.export.height
            nr = media_prepare.files(m)["a48"].with_name("audio48_nr.wav").exists()
            self.insp.load(p, t.sel_seg, t.sel_cap, same, m.has_audio, nr)
            n = len(p.segments)
            self.sel_text.setText("Legenda selecionada" if t.sel_cap else "Trecho selecionado" if t.sel_seg else f"{n} trecho{'s' * (n > 1)}")
        else:
            self.insp.load(None)
            self.sel_text.setText("Vídeo original" if self.original and self.project.plans else "Escolha um perfil e clique em Editar automaticamente")
        self._clock()

    def _reload_player(self):
        p = self.shown()
        lufs = self.project.report.get("lufs", -70.0)
        gain = 0.0 if self.original or not self.project.plans else master_gain(p, lufs + p.audio.voice_gain_db)
        self.pos = min(self.pos, max(0, self.tlv.tl.duration - 1))
        self.engine.load(p, self.project.media, gain, self.pos)
        self.tlv.set_pos(self.pos)
        self._clock()

    def edit(self, desc: str, fn):
        """Ponto único de alteração manual: aplica no EditPlan, registra desfazer e atualiza tudo."""
        p = self.plan()
        if not p or self.original:
            return
        before = p.dumps()
        try:
            if not fn(p):
                self._sync()
                return
            p.validate()
        except ValueError:
            log.exception("edição inválida")
            self._restore(before)
            return
        self.undo_stack.append((desc, before, p.dumps()))
        del self.undo_stack[:-200]
        self.redo_stack.clear()
        self._changed(desc)

    def _changed(self, desc: str):
        p = self.plan()
        tl = Timeline(p)
        p.info.update(final_ms=tl.duration, cuts=len(p.segments) - 1, zooms=sum(len(s.zooms) for s in p.segments),
                      transitions=sum(o > 0 for o in tl.overlap), captions=len(tl.captions()) if p.caption_style.enabled else 0,
                      removed_ms=max(0, p.info.get("original_ms", 0) - sum(s.duration for s in p.segments)))
        self._show_plan()
        self._mark(True)
        if not self.worker.busy:
            self.s_label.setText(desc if desc.startswith(("Desf", "Ref")) else f"Alterado: {desc[0].lower()}{desc[1:]}")

    def _restore(self, dump: str):
        q = EditPlan.loads(dump)
        self.project.plans = [q if x.id == q.id else x for x in self.project.plans]
        self.project.active = q.id

    def undo(self):
        if self.undo_stack:
            d, a, b = self.undo_stack.pop()
            self.redo_stack.append((d, a, b))
            self.original = False
            self._restore(a)
            self._changed(f"Desfeito: {d.lower()}")

    def redo(self):
        if self.redo_stack:
            d, a, b = self.redo_stack.pop()
            self.undo_stack.append((d, a, b))
            self.original = False
            self._restore(b)
            self._changed(f"Refeito: {d.lower()}")

    def choose_plan(self, pid: str):
        if pid != self.project.active or self.original:
            self.engine.set_playing(False)
            self.project.active, self.original, self.pos = pid, False, 0
            self.tlv.select()
            QTimer.singleShot(0, lambda: self._show_plan(True))      # a lista ainda está processando o clique

    def clip_status(self, pid: str, status: str):
        def fn(p):
            p.info["status"] = "sugerido" if p.info.get("status") == status else status
            return True
        self.project.active, self.original = pid, False
        QTimer.singleShot(0, lambda: self.edit("Destaque confirmado" if status == "confirmado" else "Destaque rejeitado", fn))

    def set_original(self, on: bool):
        tl = self._tl()
        src = tl.to_source(self.pos) if tl else 0
        self.engine.set_playing(False)
        self.original = on
        self.tlv.select()
        self._show_plan(False)
        self.tlv.fit()
        self.pos = src if on else self._tl().to_timeline(src) or 0
        self.engine.seek(self.pos)
        self.tlv.set_pos(self.pos)

    def _select_segment(self, i: str):
        if not self.original:
            self.tlv.select(seg=i)
            self._sync()
            if i:
                self.insp.show_segment()

    def _select_caption(self, i: str):
        self.tlv.select(cap=i)
        c = next((c for c in self.tlv.caps if c.id == i), None)
        if c and not c.start <= self.pos < c.end:
            self.seek(c.start + min(150, (c.end - c.start) // 2))
        self._sync()
        self.insp.show_caption()

    def _caption_moved(self, i, a, b):
        self.edit("Mover legenda", lambda p: ep.retime_caption(p, i, a, b))

    def split_here(self):
        self.edit("Dividir trecho", lambda p: ep.split_segment(p, self.pos))

    def join(self):
        i = self.tlv.sel_seg or (self.plan().segments[self._tl().index_at(self.pos)].id if self.plan() else "")
        self.edit("Desfazer corte", lambda p: ep.merge_with_next(p, i))

    def delete_selected(self):
        if self.tlv.sel_cap:
            self.insp._del_cap()
        elif self.tlv.sel_seg:
            i = self.tlv.sel_seg
            self.edit("Remover trecho", lambda p: ep.remove_segment(p, i))

    # ================= player =================
    def seek(self, ms: int):
        tl = self._tl()
        if tl:
            self.pos = max(0, min(int(ms), tl.duration))
            self.engine.seek(self.pos)
            self.tlv.set_pos(self.pos, follow=True)
            self._clock()

    def jump(self, d: int):
        tl = self._tl()
        if tl:
            pts = sorted({0, tl.duration, *tl.start})
            c = [x for x in pts if (x < self.pos - 40 if d < 0 else x > self.pos + 40)]
            if c:
                self.seek(c[-1] if d < 0 else c[0])

    def toggle_play(self):
        if self.project:
            self.engine.set_playing(not self.engine.playing)

    def toggle_mute(self):
        self.engine.volume = 0.0 if self.engine.volume else (self.vol.value() / 100) ** 2
        self.b_mute.setIcon(T.icon("volume" if self.engine.volume else "mute"))

    def _volume(self, v):
        self.engine.volume = (v / 100) ** 2
        self.b_mute.setIcon(T.icon("volume" if v else "mute"))
        database.set_setting("volume", v)

    def _frame(self, img, ms):
        if self.project:
            self.view.set_message("")
            self.view.set_frame(img)
            if self.engine.playing:
                self.pos = ms
                self.tlv.set_pos(ms, follow=True)
                self._clock()

    def _playing(self, on):
        self.b_play.setIcon(T.icon("pause" if on else "play"))

    def _clock(self):
        tl = self._tl()
        self.time.setText(f"{fmt(self.pos)} / {fmt(tl.duration if tl else 0)}")

    def _zoomed(self, z):
        self.zoom.blockSignals(True)
        self.zoom.setValue(round(z * 100))
        self.zoom.blockSignals(False)

    # ================= trabalhos =================
    def _job_started(self, job: Job):
        for x in (self.s_bar, self.s_cancel, self.s_time):
            x.setVisible(True)
        self.s_bar.setValue(0)
        self.s_cancel.setEnabled(True)
        self.s_label.setText("Iniciando…")
        self.left.btn.setEnabled(job.payload["kind"] in ("prepare", "export"))
        self.tick.start()
        self._elapsed()

    def _progress(self, state, text, stage, total):
        self.s_label.setText(f"{state.capitalize()}: {text} ({stage * 100:.0f}%)" if stage else f"{state.capitalize()}: {text}")
        self.s_bar.setValue(round(total * 1000))

    def _elapsed(self):
        s = self.worker.clock.elapsed() // 1000 if self.worker.busy else 0
        self.s_time.setText(f"{s // 60}:{s % 60:02}")

    def _job_finished(self, state, msg):
        self.tick.stop()
        for x in (self.s_bar, self.s_cancel, self.s_time):
            x.setVisible(False)
        self.left.btn.setEnabled(True)
        self.s_label.setText({"concluído": "Concluído", "cancelado": "Cancelado. Nada foi alterado."}.get(state, msg))

    def cancel_job(self):
        self.s_cancel.setEnabled(False)
        self.s_label.setText("Cancelando…")
        self.worker.cancel()

    def export(self):
        if not self.project or not self.project.plans or not self.features.allows("batch_export"):
            return
        pr = self.project
        m = pr.media
        d = ExportDialog(self, pr.plans, pr.plan().id, database.get_setting("export_dir", str(Path.home() / "Videos")), f"{pr.name} editado",
                         m.fps_num / m.fps_den, min(m.width, m.height))
        if not d.exec():
            return
        self.engine.set_playing(False)
        self.worker.submit(Job({"kind": "export", "media": m.to_dict(), "items": d.items(), "encoder": d.enc.value()},
                               lambda r: ResultDialog(self, r).exec(), lambda msg, x: error(self, msg, x)))

    def preferences(self):
        d = PreferencesDialog(self, self.project.media.identity if self.project else "")
        d.download.connect(lambda k: self._download_model(k))
        d.import_model.connect(lambda: (d.accept(), self._import_model()))
        d.exec()
        self.start.refresh()

    # ================= janela =================
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() and e.mimeData().urls()[0].isLocalFile():
            e.acceptProposedAction()

    def dropEvent(self, e):
        f = e.mimeData().urls()[0].toLocalFile()
        QTimer.singleShot(0, lambda: self.open_path(f) if f.lower().endswith(".autocut") else self.import_video(f))

    def closeEvent(self, e):
        if not self._confirm_leave():
            e.ignore()
            return
        self._drop_project()
        self.engine.stop()
        self.worker.shutdown()
        e.accept()


