"""Painel direito: propriedades do trecho, da legenda e do som do plano aberto."""
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import QDoubleSpinBox, QFileDialog, QHBoxLayout, QPlainTextEdit, QPushButton, QTabWidget, QVBoxLayout, QWidget

from ...domain.edit_plan import EditPlan, Timeline, Zoom, set_caption_text
from ...services.caption_builder import STYLES, style_for
from ..timeline.timeline_view import fmt
from .controls import ColorButton, Combo, Switch, ValueSlider, button, label, line, row, scroll, stacked, tool


class TextEdit(QPlainTextEdit):
    committed = Signal(str)

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        self.committed.emit(self.toPlainText())

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.committed.emit(self.toPlainText())
            return
        super().keyPressEvent(e)


class Inspector(QWidget):
    apply = Signal(str, object)                # descrição, função(plano) -> bool
    caption_time = Signal(str, int, int)

    def __init__(self):
        super().__init__()
        self.setObjectName("panel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.plan: EditPlan | None = None
        self.seg = self.cap = ""
        self._loading = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.tabBar().setDrawBase(False)
        self.tabs.addTab(scroll(self._segment()), "Trecho")
        self.tabs.addTab(scroll(self._caption()), "Legenda")
        self.tabs.addTab(scroll(self._sound()), "Som")
        lay.addWidget(self.tabs)
        self.load(None)

    def _page(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(5)
        return w, lay

    def _do(self, name, fn):
        if not self._loading and self.plan:
            self.apply.emit(name, fn)

    # ---- trecho ----
    def _segment(self):
        w, lay = self._page()
        self.seg_empty = label("Clique em um trecho da linha do tempo para ajustar.", "dim", True)
        lay.addWidget(self.seg_empty)
        self.seg_box = QWidget()
        b = QVBoxLayout(self.seg_box)
        b.setContentsMargins(0, 0, 0, 0)
        b.setSpacing(5)
        self.seg_title = label("", "h3")
        self.seg_info = label("", "dim", True)
        b.addWidget(self.seg_title)
        b.addWidget(self.seg_info)
        b.addWidget(line())
        self.frame_mode = Combo([("auto", "Acompanhar rosto"), ("center", "Centralizado"), ("manual", "Posição manual"), ("blur", "Fundo desfocado")])
        self.frame_mode.picked.connect(lambda v: self._seg("Enquadramento", reframe=v))
        self.frame_row = stacked("Enquadramento", self.frame_mode)
        b.addWidget(self.frame_row)
        self.cx = ValueSlider(0, 1, 0.01, lambda v: f"{v * 100:.0f}%", 0.5)
        self.cx.changed.connect(lambda v: self._seg("Posição do recorte", manual_cx=v))
        self.cx_row = stacked("Posição horizontal", self.cx)
        b.addWidget(self.cx_row)
        self.zoom = Switch("Zoom")
        self.zoom.toggled.connect(self._toggle_zoom)
        b.addWidget(row("Zoom de ênfase", self.zoom))
        self.zscale = ValueSlider(1.02, 1.6, 0.01, lambda v: f"{v:.2f}x".replace(".", ","), 1.12)
        self.zscale.changed.connect(lambda v: self._each_zoom(v))
        self.zscale_row = stacked("Intensidade do zoom", self.zscale)
        b.addWidget(self.zscale_row)
        self.trans = Combo([("cut", "Corte seco"), ("crossfade", "Fusão"), ("dip", "Passagem pelo preto")])
        self.trans.picked.connect(lambda v: self._seg("Transição", transition=v, transition_ms=0 if v == "cut" else 400))
        self.trans_row = stacked("Transição de entrada", self.trans)
        b.addWidget(self.trans_row)
        self.tlen = ValueSlider(0.1, 1.5, 0.05, lambda v: f"{v:.2f} s".replace(".", ","), 0.4)
        self.tlen.changed.connect(lambda v: self._seg("Duração da transição", transition_ms=round(v * 1000)))
        self.tlen_row = stacked("Duração da transição", self.tlen)
        b.addWidget(self.tlen_row)
        self.gain = ValueSlider(-24, 12, 1, lambda v: f"{v:+.0f} dB", 0)
        self.gain.changed.connect(lambda v: self._seg("Volume do trecho", gain_db=v))
        b.addWidget(stacked("Volume do trecho", self.gain))
        lay.addWidget(self.seg_box)
        lay.addStretch(1)
        return w

    def _seg(self, name, **kw):
        sid = self.seg

        def fn(p):
            s = next((s for s in p.segments if s.id == sid), None)
            if not s:
                return False
            for k, v in kw.items():
                setattr(s, k, v)
            return True
        self._do(name, fn)

    def _toggle_zoom(self, on):
        sid, k = self.seg, self.zscale.value()

        def fn(p):
            s = next((s for s in p.segments if s.id == sid), None)
            if not s:
                return False
            s.zooms = [Zoom(s.src_in, min(s.src_out, s.src_in + 2500), k)] if on else []
            return True
        self._do("Zoom", fn)

    def _each_zoom(self, v):
        sid = self.seg

        def fn(p):
            zs = [z for s in p.segments if s.id == sid for z in s.zooms]
            for z in zs:
                z.scale = v
            return bool(zs)
        self._do("Intensidade do zoom", fn)

    # ---- legenda ----
    def _caption(self):
        w, lay = self._page()
        self.cap_on = Switch("Legendas")
        self.cap_on.toggled.connect(lambda on: self._style("Legendas", enabled=on))
        lay.addWidget(row("Mostrar legendas", self.cap_on))
        lay.addWidget(line())
        self.cap_empty = label("Clique em uma legenda da linha do tempo para editar o texto e o tempo.", "dim", True)
        lay.addWidget(self.cap_empty)
        self.cap_box = QWidget()
        b = QVBoxLayout(self.cap_box)
        b.setContentsMargins(0, 0, 0, 0)
        b.setSpacing(5)
        self.text = TextEdit()
        self.text.setFixedHeight(74)
        self.text.setAccessibleName("Texto da legenda")
        self.text.setToolTip("Enter confirma")
        self.text.committed.connect(self._text)
        b.addWidget(self.text)
        self.word_hint = label("Sem tempo por palavra: a legenda aparece inteira.", "dim", True)
        b.addWidget(self.word_hint)
        t = QWidget()
        tl = QHBoxLayout(t)
        tl.setContentsMargins(0, 0, 0, 0)
        self.t0, self.t1 = QDoubleSpinBox(), QDoubleSpinBox()
        for s, n in ((self.t0, "Início"), (self.t1, "Fim")):
            s.setDecimals(2)
            s.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
            s.setRange(0, 99999)
            s.setSingleStep(0.05)
            s.setSuffix(" s")
            s.setKeyboardTracking(False)
            s.wheelEvent = lambda e: e.ignore()
            s.valueChanged.connect(self._times)
            tl.addWidget(stacked(n, s))
        b.addWidget(t)
        b.addWidget(button("Excluir legenda", self._del_cap, icon="trash"))
        lay.addWidget(self.cap_box)
        lay.addWidget(line())
        lay.addWidget(label("Estilo de todas", "h3"))
        self.preset = Combo([("minimalista", "Minimalista"), ("destaque", "Destaque de palavra"), ("gaming", "Gaming"), ("podcast", "Podcast")])
        self.preset.picked.connect(self._preset)
        lay.addWidget(row("Modelo", self.preset))
        have = set(QFontDatabase.families())
        fonts = [f for f in ("Segoe UI", "Segoe UI Semibold", "Segoe UI Black", "Arial", "Arial Black", "Bahnschrift", "Calibri", "Georgia",
                             "Impact", "Tahoma", "Trebuchet MS", "Verdana") if f in have]
        self.font_ = Combo([(f, f) for f in fonts])
        self.font_.picked.connect(lambda v: self._style("Fonte", font=v))
        lay.addWidget(row("Fonte", self.font_))
        self.size = ValueSlider(2.5, 12, 0.1, lambda v: f"{v:.1f}".replace(".", ","), 5)
        self.size.changed.connect(lambda v: self._style("Tamanho", size=v))
        lay.addWidget(stacked("Tamanho", self.size))
        self.y = ValueSlider(0.08, 0.95, 0.01, lambda v: f"{v * 100:.0f}%", 0.86)
        self.y.changed.connect(lambda v: self._style("Posição", y=v))
        lay.addWidget(stacked("Posição vertical", self.y))
        self.ow = ValueSlider(0, 0.25, 0.01, lambda v: f"{v * 100:.0f}%", 0.1)
        self.ow.changed.connect(lambda v: self._style("Contorno", outline_width=v))
        lay.addWidget(stacked("Espessura do contorno", self.ow))
        self.colors = {}
        for k, n in (("color", "Cor do texto"), ("highlight", "Palavra ativa"), ("outline", "Contorno / fundo")):
            c = ColorButton(n)
            c.setFixedWidth(86)
            c.changed.connect(lambda v, k=k, n=n: self._style(n, **{k: v}))
            self.colors[k] = c
            lay.addWidget(row(n, c))
        lay.addStretch(1)
        return w

    def _style(self, name, **kw):
        def fn(p):
            for k, v in kw.items():
                setattr(p.caption_style, k, v)
            return True
        self._do(name, fn)

    def _preset(self, v):
        def fn(p):
            on = p.caption_style.enabled
            p.caption_style = style_for(v, p.export.height > p.export.width)
            p.caption_style.enabled = on
            return True
        self._do("Modelo de legenda", fn)

    def _text(self, t):
        cid = self.cap
        c = next((c for c in self.plan.captions if c.id == cid), None) if self.plan else None
        if c and " ".join(t.split()) != c.text:
            self._do("Texto da legenda", lambda p: set_caption_text(p, cid, t))

    def _times(self, _):
        if not self._loading and self.cap:
            self.caption_time.emit(self.cap, round(self.t0.value() * 1000), round(self.t1.value() * 1000))

    def _del_cap(self):
        cid = self.cap

        def fn(p):
            n = len(p.captions)
            p.captions = [c for c in p.captions if c.id != cid]
            return len(p.captions) < n
        self._do("Excluir legenda", fn)

    # ---- som ----
    def _sound(self):
        w, lay = self._page()
        self.norm = Switch()
        self.norm.toggled.connect(lambda on: self._audio("Nivelar volume", normalize=on))
        lay.addWidget(row("Nivelar volume", self.norm, "Ajusta o volume geral para um nível padrão, sem estourar."))
        self.lufs = Combo([(-14.0, "Alto (−14)"), (-16.0, "Médio (−16)"), (-19.0, "Baixo (−19)"), (-23.0, "TV (−23)")])
        self.lufs.picked.connect(lambda v: self._audio("Nível", target_lufs=v))
        lay.addWidget(row("Nível", self.lufs, "Volume percebido do vídeo final, em LUFS."))
        self.dn = Switch()
        self.dn.toggled.connect(lambda on: self._audio("Reduzir ruído", denoise=on))
        self.dn_row = row("Reduzir ruído", self.dn)
        lay.addWidget(self.dn_row)
        self.dn_hint = label("O resultado da redução de ruído será ouvido na exportação.", "dim", True)
        lay.addWidget(self.dn_hint)
        self.voice = ValueSlider(-24, 12, 1, lambda v: f"{v:+.0f} dB", 0)
        self.voice.changed.connect(lambda v: self._audio("Volume da gravação", voice_gain_db=v))
        lay.addWidget(stacked("Volume da gravação", self.voice))
        lay.addWidget(line())
        lay.addWidget(label("Trilha", "h3"))
        r = QWidget()
        rl = QHBoxLayout(r)
        rl.setContentsMargins(0, 0, 0, 0)
        self.music = QPushButton()
        self.music.setAccessibleName("Trilha sonora")
        self.music.clicked.connect(self._pick)
        rl.addWidget(self.music, 1)
        self.music_x = tool("x", "Remover a trilha", lambda: self._audio("Remover trilha", music_path=""))
        rl.addWidget(self.music_x)
        lay.addWidget(r)
        self.mv = ValueSlider(-40, 0, 1, lambda v: f"{v:.0f} dB", -20)
        self.mv.changed.connect(lambda v: self._audio("Volume da trilha", music_volume_db=v))
        self.mv_row = stacked("Volume da trilha", self.mv)
        lay.addWidget(self.mv_row)
        self.duck = Switch()
        self.duck.toggled.connect(lambda on: self._audio("Baixar na fala", duck=on))
        self.duck_row = row("Baixar durante a fala", self.duck)
        lay.addWidget(self.duck_row)
        lay.addWidget(line())
        self.color = Switch()
        self.color.toggled.connect(lambda on: self._do("Cor realçada", lambda p: setattr(p, "color", on) or True))
        lay.addWidget(row("Cor realçada", self.color))
        lay.addStretch(1)
        return w

    def _pick(self):
        f, _ = QFileDialog.getOpenFileName(self, "Escolher trilha", str(Path.home() / "Music"),
                                           "Áudio (*.mp3 *.wav *.m4a *.aac *.flac *.ogg *.opus)")
        if f:
            self._audio("Trilha", music_path=f)

    def _audio(self, name, **kw):
        def fn(p):
            for k, v in kw.items():
                setattr(p.audio, k, v)
            return True
        self._do(name, fn)

    # ---- sincronização com o plano ----
    def show_segment(self):
        self.tabs.setCurrentIndex(0)

    def show_caption(self):
        self.tabs.setCurrentIndex(1)

    def load(self, plan: EditPlan | None, seg: str = "", cap: str = "", same_ratio: bool = True, has_audio: bool = True, nr_ready: bool = True):
        self._loading = True
        self.plan, self.seg, self.cap = plan, seg, cap
        self.setEnabled(plan is not None)
        s = next((s for s in plan.segments if s.id == seg), None) if plan else None
        self.seg_box.setVisible(s is not None)
        self.seg_empty.setVisible(s is None)
        if s:
            i = plan.segments.index(s)
            tl = Timeline(plan)
            self.seg_title.setText(f"Trecho {i + 1} de {len(plan.segments)}")
            self.seg_info.setText(f"{fmt(tl.start[i])} a {fmt(tl.seg_end(i))}  ·  {s.duration / 1000:.1f} s\n"
                                  f"No original: {fmt(s.src_in)} a {fmt(s.src_out)}\n{s.reason}".replace(".", ",", 1))
            self.frame_row.setVisible(not same_ratio)
            self.frame_mode.set(s.reframe)
            self.cx_row.setVisible(not same_ratio and s.reframe == "manual")
            self.cx.set(s.manual_cx)
            self.zoom.setChecked(bool(s.zooms))
            self.zscale_row.setVisible(bool(s.zooms))
            if s.zooms:
                self.zscale.set(s.zooms[0].scale)
            self.trans_row.setVisible(i > 0)
            self.trans.set(s.transition)
            self.tlen_row.setVisible(i > 0 and s.transition != "cut")
            self.tlen.set(max(0.1, s.transition_ms / 1000))
            self.gain.set(s.gain_db)
        c = next((c for c in plan.captions if c.id == cap), None) if plan else None
        self.cap_box.setVisible(c is not None)
        self.cap_empty.setVisible(c is None)
        if c:
            if self.text.toPlainText() != c.text:
                self.text.setPlainText(c.text)
            self.word_hint.setVisible(not c.words)
            t = next((x for x in Timeline(plan).captions() if x.id == cap), None)
            if t:
                self.t0.setValue(t.start / 1000)
                self.t1.setValue(t.end / 1000)
        if plan:
            st, a = plan.caption_style, plan.audio
            self.cap_on.setChecked(st.enabled)
            self.cap_on.setEnabled(bool(plan.captions))
            self.preset.set(st.preset if st.preset in STYLES else "minimalista")
            self.font_.set(st.font)
            self.size.set(st.size)
            self.y.set(st.y)
            self.ow.set(st.outline_width)
            for k, b in self.colors.items():
                b.set(getattr(st, k))
            self.norm.setChecked(a.normalize)
            self.lufs.set(a.target_lufs)
            self.lufs.setEnabled(a.normalize)
            self.dn.setChecked(a.denoise)
            self.dn_row.setEnabled(has_audio)
            self.dn_hint.setVisible(a.denoise and not nr_ready)
            self.voice.set(a.voice_gain_db)
            m = a.music_path
            self.music.setText(self.music.fontMetrics().elidedText(Path(m).name, Qt.TextElideMode.ElideMiddle, 160) if m else "Escolher arquivo…")
            self.music_x.setEnabled(bool(m))
            self.mv_row.setEnabled(bool(m))
            self.duck_row.setEnabled(bool(m))
            self.mv.set(a.music_volume_db)
            self.duck.setChecked(a.duck)
            self.color.setChecked(plan.color)
        self._loading = False
