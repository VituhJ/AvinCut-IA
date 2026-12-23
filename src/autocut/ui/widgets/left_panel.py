"""Painel esquerdo: arquivo, perfis, ajustes e clipes gerados."""
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QButtonGroup, QFileDialog, QGridLayout, QHBoxLayout, QListWidget, QListWidgetItem, QPushButton, QSpinBox, QTabWidget,
                               QVBoxLayout, QWidget)

from ...domain.edit_plan import EditPlan
from ...domain.presets import PRESETS, EditSettings
from ..theme import theme as T
from ..timeline.timeline_view import fmt
from .controls import Combo, Segmented, Switch, ValueSlider, button, label, line, row, scroll, stacked, tool

LANGS = [("auto", "Detectar"), ("pt", "Português"), ("en", "Inglês"), ("es", "Espanhol"), ("fr", "Francês"), ("it", "Italiano"),
         ("de", "Alemão"), ("ja", "Japonês")]


class ClipRow(QWidget):
    status = Signal(str, str)

    def __init__(self, plan: EditPlan):
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 6, 8)
        lay.setSpacing(3)
        top = QHBoxLayout()
        st = plan.info.get("status", "")
        name = label(plan.name, "h3")
        top.addWidget(name, 1)
        i = plan.info
        if plan.mode == "short":
            s = label(f"{i.get('score', 0):.0f}")
            s.setToolTip("Nota de 0 a 100 calculada por regras (gancho, fala, energia, começo e final).\nNão é previsão de audiência.")
            s.setStyleSheet(f"color:{T.ACCENT}; font-weight:600;")
            top.addWidget(s)
            ok = tool("check", "Confirmar este destaque", lambda: self.status.emit(plan.id, "confirmado"))
            no = tool("x", "Rejeitar este destaque", lambda: self.status.emit(plan.id, "rejeitado"))
            if st == "confirmado":
                ok.setIcon(T.icon("check", T.OK))
            if st == "rejeitado":
                no.setIcon(T.icon("x", T.BAD))
                name.setStyleSheet(f"color:{T.FAINT}; text-decoration: line-through;")
            top.addWidget(ok)
            top.addWidget(no)
        lay.addLayout(top)
        meta = f"{fmt(i.get('final_ms', 0), False)}  ·  {plan.export.width}x{plan.export.height}"
        if st == "confirmado":
            meta += "  ·  confirmado"
        lay.addWidget(label(meta, "dim"))
        if plan.mode == "short":
            why = "; ".join(i.get("reasons", []))
            lay.addWidget(label(why[:1].upper() + why[1:] + ".", "dim", True))


class LeftPanel(QWidget):
    edit_clicked = Signal()
    settings_changed = Signal()
    plan_chosen = Signal(str)
    clip_status = Signal(str, str)
    replace_media = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("panel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.st = EditSettings()
        self._loading = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.tabBar().setDrawBase(False)
        self.tabs.addTab(self._style_tab(), "Estilo")
        self.tabs.addTab(scroll(self._adjust_tab()), "Ajustes")
        self.tabs.addTab(self._clips_tab(), "Clipes")
        lay.addWidget(self.tabs, 1)
        lay.addWidget(line())
        foot = QVBoxLayout()
        foot.setContentsMargins(12, 10, 12, 12)
        self.btn = button("EDITAR AUTOMATICAMENTE", self.edit_clicked.emit, True, "wand")
        self.btn.setMinimumHeight(42)
        self.btn.setToolTip("Analisa o vídeo e monta a edição com o perfil escolhido (Ctrl+E)")
        foot.addWidget(self.btn)
        lay.addLayout(foot)

    # ---- Estilo ----
    def _style_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(12, 12, 12, 8)
        lay.setSpacing(8)
        head = QHBoxLayout()
        self.media_name = label("", "h3")
        head.addWidget(self.media_name, 1)
        head.addWidget(tool("folder", "Trocar o vídeo do projeto", self.replace_media.emit))
        lay.addLayout(head)
        self.media_info = label("", "dim", True)
        lay.addWidget(self.media_info)
        lay.addWidget(line())
        grid = QGridLayout()
        grid.setSpacing(6)
        self.presets = QButtonGroup(self)
        for i, p in enumerate(PRESETS.values()):
            b = QPushButton(p.name)
            b.setCheckable(True)
            b.setProperty("preset", True)
            b.setToolTip(p.hint)
            b.setMinimumHeight(36)
            self.presets.addButton(b, i)
            grid.addWidget(b, i // 2, i % 2)
        self.presets.idClicked.connect(self._preset)
        lay.addLayout(grid)
        self.hint = label("", "dim", True)
        self.hint.setMinimumHeight(34)
        self.hint.setAlignment(Qt.AlignmentFlag.AlignTop)
        lay.addWidget(self.hint)
        self.intensity = Segmented([("leve", "Leve"), ("media", "Média"), ("alta", "Alta")], "media")
        self.intensity.changed.connect(lambda v: self._set(intensity=v))
        lay.addWidget(stacked("Intensidade da edição", self.intensity, "Quanto maior, mais pausas são cortadas e mais ênfases aparecem."))
        self.outputs = Segmented([("completo", "Completo"), ("shorts", "Shorts"), ("ambos", "Ambos")], "ambos")
        self.outputs.changed.connect(lambda v: self._set(outputs=v))
        lay.addWidget(stacked("O que gerar", self.outputs))
        lay.addStretch(1)
        return scroll(w)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._fit_rows()

    def showEvent(self, e):
        super().showEvent(e)
        self._fit_rows()

    def _fit_rows(self):
        for lst in (self.clips,):
            w = lst.viewport().width()
            for i in range(lst.count()):
                it = lst.item(i)
                r = lst.itemWidget(it)
                if r:
                    s = r.sizeHint()
                    s.setWidth(w)
                    s.setHeight(max(r.minimumSizeHint().height(), r.layout().heightForWidth(w)))
                    it.setSizeHint(s)

    # ---- Ajustes ----
    def _adjust_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(4)
        sec = lambda v: f"{v:.2f} s".replace(".", ",")  # noqa: E731

        def sw(name, attr, tip="", tri=True):
            s = Switch(name)
            s.toggled.connect(lambda on: self._set(**{attr: on}))
            lay.addWidget(row(name, s, tip))
            return s
        lay.addWidget(label("Cortes", "h3"))
        self.silence = sw("Remover pausas", "remove_silence", "Desligue quando o silêncio faz parte da narrativa.")
        self.pause = ValueSlider(0.2, 6, 0.05, sec, 0.7)
        self.pause.changed.connect(lambda v: self._set(min_pause_ms=round(v * 1000)))
        lay.addWidget(stacked("Cortar pausas maiores que", self.pause))
        self.before = ValueSlider(0, 1, 0.01, sec, 0.14)
        self.before.changed.connect(lambda v: self._set(pad_before_ms=round(v * 1000)))
        lay.addWidget(stacked("Margem antes da fala", self.before))
        self.after = ValueSlider(0, 1.2, 0.01, sec, 0.22)
        self.after.changed.connect(lambda v: self._set(pad_after_ms=round(v * 1000)))
        lay.addWidget(stacked("Margem depois da fala", self.after))
        self.target = Combo([(0, "Sem limite"), (60, "1 min"), (180, "3 min"), (300, "5 min"), (480, "8 min"), (600, "10 min"), (900, "15 min")])
        self.target.picked.connect(lambda v: self._set(target_ms=v * 1000))
        lay.addWidget(row("Duração desejada", self.target, "Limite do vídeo completo. Ficam os trechos de maior nota, na ordem original."))
        lay.addWidget(line())
        lay.addWidget(label("Visual", "h3"))
        self.captions = sw("Legendas", "captions")
        self.zoom = sw("Zoom de ênfase", "zoom")
        self.trans = sw("Transições suaves", "transitions", "Aplicadas só onde um trecho longo foi removido.")
        self.color = sw("Cor realçada", "color", "Leve aumento de contraste e saturação.")
        self.aspect = Combo([("16:9", "16:9"), ("9:16", "9:16"), ("1:1", "1:1")])
        self.aspect.picked.connect(lambda v: self._set(aspect=v))
        lay.addWidget(row("Formato do completo", self.aspect))
        self.saspect = Combo([("9:16", "9:16"), ("1:1", "1:1"), ("16:9", "16:9")])
        self.saspect.picked.connect(lambda v: self._set(shorts_aspect=v))
        lay.addWidget(row("Formato dos Shorts", self.saspect))
        lay.addWidget(line())
        lay.addWidget(label("Áudio", "h3"))
        self.denoise = sw("Reduzir ruído", "denoise")
        self.music = QPushButton()
        self.music.clicked.connect(self._pick_music)
        mr = QWidget()
        ml = QHBoxLayout(mr)
        ml.setContentsMargins(0, 0, 0, 0)
        ml.addWidget(self.music, 1)
        self.music_x = tool("x", "Remover a trilha", lambda: (self._set(music_path=""), self._music_text()))
        ml.addWidget(self.music_x)
        lay.addWidget(stacked("Trilha sonora", mr, "Use um arquivo seu ou com licença. O volume baixa sozinho durante a fala."))
        lay.addWidget(line())
        lay.addWidget(label("Shorts", "h3"))

        def spin(a, b, v, attr, k=1, suffix=""):
            s = QSpinBox()
            s.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
            s.setAlignment(Qt.AlignmentFlag.AlignRight)
            s.setMinimumWidth(70)
            s.setRange(a, b)
            s.setValue(v)
            s.setSuffix(suffix)
            s.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            s.wheelEvent = lambda e: e.ignore()
            s.valueChanged.connect(lambda x: self._set(**{attr: x * k}))
            return s
        self.count = spin(1, 20, 3, "shorts_count")
        lay.addWidget(row("Quantidade máxima", self.count))
        self.smin = spin(3, 170, 15, "shorts_min_ms", 1000, " s")
        lay.addWidget(row("Duração mínima", self.smin))
        self.smax = spin(5, 180, 60, "shorts_max_ms", 1000, " s")
        lay.addWidget(row("Duração máxima", self.smax))
        lay.addWidget(line())
        self.lang = Combo(LANGS)
        self.lang.picked.connect(lambda v: self._set(language=v))
        lay.addWidget(row("Idioma da fala", self.lang))
        lay.addWidget(button("Voltar aos valores do perfil", self._reset))
        lay.addStretch(1)
        return w

    def _pick_music(self):
        f, _ = QFileDialog.getOpenFileName(self, "Escolher trilha", str(Path.home() / "Music"),
                                           "Áudio (*.mp3 *.wav *.m4a *.aac *.flac *.ogg *.opus)")
        if f:
            self._set(music_path=f)
            self._music_text()

    def _music_text(self):
        p = self.st.music_path
        self.music.setText(self.music.fontMetrics().elidedText(Path(p).name, Qt.TextElideMode.ElideMiddle, 170) if p else "Escolher arquivo…")
        self.music_x.setEnabled(bool(p))

    # ---- Clipes ----
    def _clips_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(12, 12, 12, 8)
        lay.setSpacing(8)
        self.clips = QListWidget()
        self.clips.setAccessibleName("Clipes gerados")
        self.clips.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.clips.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.clips.currentItemChanged.connect(lambda it, _: it and not self._loading and self.plan_chosen.emit(it.data(Qt.ItemDataRole.UserRole)))
        self.empty = label("Os clipes aparecem aqui depois da edição automática.", "dim", True)
        lay.addWidget(self.empty)
        lay.addWidget(self.clips, 1)
        self.report = label("", "dim", True)
        self.report.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.notes = label("", "warn", True)
        lay.addWidget(line())
        lay.addWidget(self.report)
        lay.addWidget(self.notes)
        return w

    def set_plans(self, plans: list[EditPlan], active: str, notes: list[str]):
        self._loading = True
        self.clips.clear()
        for p in plans:
            it = QListWidgetItem()
            it.setData(Qt.ItemDataRole.UserRole, p.id)
            it.setData(Qt.ItemDataRole.AccessibleTextRole, p.name)
            r = ClipRow(p)
            r.status.connect(self.clip_status)
            self.clips.addItem(it)
            self.clips.setItemWidget(it, r)
            if p.id == active:
                self.clips.setCurrentItem(it)
        self.empty.setVisible(not plans)
        self._fit_rows()
        self._loading = False
        plan = next((p for p in plans if p.id == active), None)
        if plan:
            i = plan.info
            bits = [f"{fmt(i.get('original_ms', 0), False)} → {fmt(i.get('final_ms', 0), False)}", f"{fmt(i.get('removed_ms', 0))} removidos",
                    f"{i.get('cuts', 0)} cortes", f"{i.get('captions', 0)} legendas", f"{i.get('zooms', 0)} zooms",
                    f"{i.get('transitions', 0)} transições"]
            if i.get("framing", "original") != "original":
                bits.append("enquadramento: " + i["framing"])
            self.report.setText("  ·  ".join(bits))
            n = list(dict.fromkeys([*i.get("notes", []), *notes]))
            self.notes.setText("\n".join(n))
            self.notes.setVisible(bool(n))
        else:
            self.report.setText("")
            self.notes.setVisible(False)

    # ---- estado ----
    def _set(self, **kw):
        if self._loading:
            return
        for k, v in kw.items():
            setattr(self.st, k, v)
        self.settings_changed.emit()

    def _preset(self, i: int):
        if self._loading or i < 0:
            return
        self.st.preset = list(PRESETS)[i]
        self._reset(keep_output=False)

    def _reset(self, keep_output: bool = True):
        for k in ("pad_before_ms", "pad_after_ms", "min_pause_ms", "captions", "caption_style", "zoom", "transitions", "color", "denoise"):
            setattr(self.st, k, None)
        if not keep_output:
            self.st.outputs = None
        self.st.remove_silence = True
        self.load(self.st)
        self.settings_changed.emit()

    def load(self, st: EditSettings):
        self._loading = True
        self.st = st
        p = st.resolved()
        self.presets.button(list(PRESETS).index(st.preset)).setChecked(True)
        self.hint.setText(p.hint)
        self.intensity.set(st.intensity)
        self.outputs.set(p.outputs)
        self.silence.setChecked(st.remove_silence)
        self.pause.set(p.min_pause_ms / 1000)
        self.before.set(p.pad_before_ms / 1000)
        self.after.set(p.pad_after_ms / 1000)
        self.target.set(st.target_ms // 1000)
        self.captions.setChecked(p.captions)
        self.zoom.setChecked(p.zoom)
        self.trans.setChecked(p.transition != "cut")
        self.color.setChecked(p.color)
        self.denoise.setChecked(p.denoise)
        self.aspect.set(st.aspect)
        self.saspect.set(st.shorts_aspect)
        self.count.setValue(st.shorts_count)
        self.smin.setValue(st.shorts_min_ms // 1000)
        self.smax.setValue(st.shorts_max_ms // 1000)
        self.lang.set(st.language)
        self._music_text()
        self._loading = False

    def set_media(self, m):
        n = Path(m.path).name
        self.media_name.setText(self.media_name.fontMetrics().elidedText(n, Qt.TextElideMode.ElideMiddle, 210))
        self.media_name.setToolTip(m.path)
        fps = f"{m.fps_num / m.fps_den:.2f}".rstrip("0").rstrip(".").replace(".", ",")
        au = f"{m.audio_codec.upper()} {m.audio_channels} canais" if m.has_audio else "sem áudio"
        ex = (" · taxa variável" if m.vfr else "") + (f" · girado {m.rotation}°" if m.rotation else "") + (" · HDR" if m.hdr else "")
        self.media_info.setText(f"{m.width}x{m.height} · {fps} fps · {fmt(m.duration_ms, False)}\n{m.video_codec.upper()} · {au}{ex}")
