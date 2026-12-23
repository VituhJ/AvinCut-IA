import shutil
from pathlib import Path

from PySide6.QtCore import QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QDialog, QFileDialog, QHBoxLayout, QLineEdit, QMessageBox, QRadioButton,
                               QVBoxLayout, QWidget)

from ... import APP_NAME, __version__
from ...domain.edit_plan import EditPlan, Timeline
from ...infrastructure import capabilities, database, paths
from ...services import cache, model_manager
from ...services.render_engine import bitrate, safe_name
from ..timeline.timeline_view import fmt
from ..widgets.controls import Combo, Switch, button, label, line, row, scroll


def mb(n: float) -> str:
    return f"{n / 1e9:.1f} GB".replace(".", ",") if n >= 1e9 else f"{n / 1e6:.0f} MB"


def ask(parent, title: str, text: str, yes: str, no: str = "Cancelar", extra: str = "") -> str:
    """Retorna 'yes', 'no' ou 'extra'."""
    b = QMessageBox(parent)
    b.setWindowTitle(APP_NAME)
    b.setText(f"<b>{title}</b>")
    b.setInformativeText(text)
    y = b.addButton(yes, QMessageBox.ButtonRole.AcceptRole)
    x = b.addButton(extra, QMessageBox.ButtonRole.DestructiveRole) if extra else None
    n = b.addButton(no, QMessageBox.ButtonRole.RejectRole)
    b.setDefaultButton(y)
    b.setEscapeButton(n)
    b.exec()
    return "yes" if b.clickedButton() is y else "extra" if x and b.clickedButton() is x else "no"


def error(parent, message: str, detail: str = ""):
    b = QMessageBox(parent)
    b.setWindowTitle(APP_NAME)
    b.setText(message)
    if detail:
        b.setDetailedText(detail)
    b.addButton("Fechar", QMessageBox.ButtonRole.AcceptRole)
    b.exec()


class Dialog(QDialog):
    def __init__(self, parent, title: str, width: int):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(width)
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(20, 18, 20, 16)
        self.lay.setSpacing(10)

    def buttons(self, *bs):
        r = QHBoxLayout()
        r.addStretch(1)
        for b in bs:
            r.addWidget(b)
        self.lay.addLayout(r)


class ModelDialog(Dialog):
    """Consentimento explícito antes de qualquer download."""

    def __init__(self, parent, preferred: str = "small"):
        super().__init__(parent, "Modelo de transcrição", 500)
        self.choice = ""
        self.lay.addWidget(label("Falta o modelo que transcreve a fala", "h2"))
        self.lay.addWidget(label("O AutoCut precisa baixá-lo uma única vez para criar legendas e entender o texto. Depois disso, tudo funciona "
                                 "sem internet. Seus vídeos nunca saem deste computador.", "dim", True))
        self.group = QButtonGroup(self)
        self.items = model_manager.manifest()
        for i, m in enumerate(self.items):
            r = QRadioButton(f"{m['title']}  ·  {mb(model_manager.total_size(m))}")
            r.setChecked(m["key"] == preferred)
            self.group.addButton(r, i)
            self.lay.addWidget(r)
            h = label(m["hint"], "dim")
            h.setContentsMargins(26, 0, 0, 4)
            self.lay.addWidget(h)
        self.lay.addWidget(label("Origem: huggingface.co (Whisper, licença MIT). O arquivo é conferido por SHA-256. "
                                 f"Espaço livre: {mb(shutil.disk_usage(paths.models_dir()).free)}.", "dim", True))
        self.buttons(button("Editar sem transcrição", lambda: self._go("sem")), button("Já tenho o modelo…", lambda: self._go("pasta")),
                     button("Baixar", lambda: self._go("baixar"), True))

    def _go(self, c):
        self.choice = c
        self.accept()

    def model(self) -> str:
        return self.items[self.group.checkedId()]["key"]


class ExportDialog(Dialog):
    def __init__(self, parent, plans: list[EditPlan], active: str, folder: str, base: str, src_fps: float, src_short: int):
        super().__init__(parent, "Exportar", 560)
        self.plans = plans
        self.lay.addWidget(label("Exportar vídeo", "h2"))
        box = QWidget()
        bl = QVBoxLayout(box)
        bl.setContentsMargins(0, 0, 0, 0)
        self.checks = []
        for p in plans:
            c = QCheckBox(f"{p.name}   {fmt(Timeline(p).duration, False)}   {p.export.width}x{p.export.height}")
            st = p.info.get("status")
            c.setChecked(p.id == active or st == "confirmado")
            c.toggled.connect(self._update)
            self.checks.append(c)
            bl.addWidget(c)
        s = scroll(box)
        s.setFixedHeight(min(170, 30 * len(plans) + 8))
        self.lay.addWidget(s)
        if len(plans) > 1:
            r = QHBoxLayout()
            r.addWidget(button("Marcar todos", lambda: [c.setChecked(True) for c in self.checks]))
            r.addWidget(button("Só o aberto", lambda: [c.setChecked(p.id == active) for c, p in zip(self.checks, plans)]))
            r.addStretch(1)
            self.lay.addLayout(r)
        self.lay.addWidget(line())
        self.res = Combo([(720, "720p"), (1080, "1080p")], min(plans[0].export.width, plans[0].export.height))
        self.quality = Combo([("baixa", "Menor arquivo"), ("media", "Equilibrada"), ("alta", "Alta")], plans[0].export.quality)
        self.fps = Combo([(0, f"Original ({src_fps:.4g})".replace(".", ",")), (24, "24"), (25, "25"), (30, "30"), (60, "60")], 0)
        caps = capabilities.detect()["encoders"]
        self.enc = Combo([("auto", "Automático (CPU)")] + [(k, capabilities.ENCODERS[k]) for k, e in caps.items() if e["ok"]],
                         database.get_setting("encoder", "auto"))
        for w in (self.res, self.quality, self.fps, self.enc):
            w.setMinimumWidth(210)
            w.picked.connect(self._update)
        self.lay.addWidget(row("Resolução", self.res))
        self.up = label("O vídeo original tem resolução menor: ampliar não acrescenta detalhes.", "dim", True)
        self.src_short = src_short
        self.lay.addWidget(self.up)
        self.lay.addWidget(row("Qualidade", self.quality))
        self.lay.addWidget(row("Quadros por segundo", self.fps))
        self.lay.addWidget(row("Codificador", self.enc))
        self.srt, self.ass = Switch(), Switch()
        self.srt.setChecked(database.get_setting("export_srt", False))
        self.lay.addWidget(row("Salvar legendas em SRT", self.srt))
        self.lay.addWidget(row("Salvar legendas em ASS", self.ass))
        self.lay.addWidget(line())
        self.base = QLineEdit(base)
        self.base.textChanged.connect(self._update)
        self.lay.addWidget(row("Nome do arquivo", self.base, stretch=True))
        fr = QWidget()
        fl = QHBoxLayout(fr)
        fl.setContentsMargins(0, 0, 0, 0)
        self.folder = QLineEdit(folder)
        self.folder.setReadOnly(True)
        fl.addWidget(self.folder, 1)
        fl.addWidget(button("Mudar…", self._pick))
        self.lay.addWidget(row("Pasta", fr, stretch=True))
        self.info = label("", "dim", True)
        self.lay.addWidget(self.info)
        self.ok = button("Exportar", self.accept, True, "export")
        self.buttons(button("Cancelar", self.reject), self.ok)
        self._update()

    def _pick(self):
        d = QFileDialog.getExistingDirectory(self, "Pasta de destino", self.folder.text())
        if d:
            self.folder.setText(str(Path(d)))
            self._update()

    def chosen(self) -> list[EditPlan]:
        out = []
        for p, c in zip(self.plans, self.checks):
            if c.isChecked():
                q = p.clone()
                e = q.export
                k = self.res.value() / min(e.width, e.height)
                e.width, e.height, e.quality = round(e.width * k / 2) * 2, round(e.height * k / 2) * 2, self.quality.value()
                if self.fps.value():
                    e.fps_num, e.fps_den = self.fps.value(), 1
                out.append(q)
        return out

    def _update(self, *_):
        ps = self.chosen()
        size = sum((bitrate(p) + 192000) / 8 * Timeline(p).duration / 1000 for p in ps)
        self.up.setVisible(self.res.value() > self.src_short)
        self.ok.setEnabled(bool(ps) and bool(self.base.text().strip()))
        self.info.setText(f"{len(ps)} arquivo(s), até cerca de {mb(size)}. Arquivos existentes nunca são substituídos." if ps else "Marque ao menos um clipe.")

    def items(self) -> list[dict]:
        base = safe_name(self.base.text())
        folder = Path(self.folder.text())
        ps = self.chosen()
        out = []
        for p in ps:
            name = base if len(ps) == 1 and p.mode == "full" else f"{base} - {safe_name(p.name)}"
            out.append({"plan": p.to_dict(), "dest": str(folder / f"{name}.mp4"), "srt": self.srt.isChecked(), "ass": self.ass.isChecked()})
        database.set_setting("encoder", self.enc.value())
        database.set_setting("export_srt", self.srt.isChecked())
        database.set_setting("export_dir", str(folder))
        return out


class ResultDialog(Dialog):
    def __init__(self, parent, results: list[dict]):
        super().__init__(parent, "Exportação concluída", 540)
        self.lay.addWidget(label("Exportação concluída e verificada", "h2"))
        for r in results:
            b = QWidget()
            h = QHBoxLayout(b)
            h.setContentsMargins(0, 4, 0, 4)
            v = QVBoxLayout()
            v.setSpacing(1)
            v.addWidget(label(Path(r["path"]).name, "h3", True))
            v.addWidget(label(f"{r['width']}x{r['height']} · {r['fps']:.4g} fps · {fmt(r['duration_ms'], False)} · {mb(r['size_bytes'])} · "
                              f"{r['encoder_name']} · {r['seconds']:.0f} s", "dim", True))
            if r["notes"]:
                v.addWidget(label("\n".join(r["notes"]), "warn", True))
            h.addLayout(v, 1)
            h.addWidget(button("Abrir vídeo", lambda p=r["path"]: QDesktopServices.openUrl(QUrl.fromLocalFile(p))))
            self.lay.addWidget(b)
        folder = str(Path(results[0]["path"]).parent)
        self.buttons(button("Fechar", self.accept), button("Abrir pasta", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(folder)), True, "folder"))


class PreferencesDialog(Dialog):
    download = Signal(str)
    import_model = Signal()
    models_changed = Signal()

    def __init__(self, parent, keep_media: str = ""):
        super().__init__(parent, "Preferências", 560)
        self.lay.setSpacing(6)
        self.keep = keep_media
        self.lay.addWidget(label("Desempenho", "h2"))
        p = Combo([("economico", "Econômico"), ("equilibrado", "Equilibrado"), ("rapido", "Rápido")], database.get_setting("performance", "equilibrado"))
        p.picked.connect(lambda v: database.set_setting("performance", v))
        self.lay.addWidget(row("Uso do processador na análise", p, "Econômico usa menos núcleos e uma busca mais simples na transcrição."))
        c = capabilities.detect()
        ok = [capabilities.ENCODERS[k] for k, e in c["encoders"].items() if e["ok"]]
        gpu = "GPU NVIDIA" if c["cuda_devices"] else "CPU (nenhuma GPU compatível com a transcrição)"
        self.lay.addWidget(label(f"Transcrição: {gpu}.\nCodificadores testados: {', '.join(ok) or 'nenhum'}.", "dim", True))
        self.lay.addWidget(line())
        self.lay.addWidget(label("Modelos de transcrição", "h2"))
        self.mbox = QVBoxLayout()
        self.lay.addLayout(self.mbox)
        self._models()
        self.lay.addWidget(button("Instalar de uma pasta…", self.import_model.emit))
        self.lay.addWidget(line())
        self.lay.addWidget(label("Armazenamento", "h2"))
        self.size = label("", "dim", True)
        self.lay.addWidget(self.size)
        lim = Combo([(5, "5 GB"), (10, "10 GB"), (20, "20 GB"), (50, "50 GB"), (100, "100 GB")], database.get_setting("cache_gb", 20))
        lim.picked.connect(lambda v: database.set_setting("cache_gb", v))
        self.lay.addWidget(row("Limite do cache", lim, "Ao passar do limite, os dados dos vídeos menos usados são apagados."))
        r = QHBoxLayout()
        r.addWidget(button("Limpar cache…", self._clear))
        r.addWidget(button("Abrir registros técnicos", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(paths.logs_dir())))))
        r.addStretch(1)
        self.lay.addLayout(r)
        self.lay.addWidget(line())
        self.lay.addWidget(label(f"{APP_NAME} {__version__}. Tudo é processado neste computador, sem envio de vídeos, áudios, textos ou estatísticas. "
                                 "A internet só é usada quando você baixa um modelo.", "dim", True))
        self.buttons(button("Licenças", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(paths.resource_root() / "THIRD_PARTY_NOTICES.txt")))),
                     button("Fechar", self.accept, True))
        self._size()

    def _models(self):
        while self.mbox.count():
            w = self.mbox.takeAt(0).widget()
            if w:
                w.deleteLater()
        for m in model_manager.manifest():
            k = m["key"]
            if model_manager.installed(k):
                b = button("Remover", lambda k=k, m=m: self._remove(k, m))
            else:
                b = button("Baixar", lambda k=k: (self.download.emit(k), self.accept()))
            st = "instalado" if model_manager.installed(k) else mb(model_manager.total_size(m))
            self.mbox.addWidget(row(f"{m['title']} ({k})  ·  {st}", b))

    def _remove(self, k, m):
        if ask(self, "Remover este modelo?", f"{m['title']} ocupa {mb(model_manager.total_size(m))}. Será preciso baixá-lo de novo para usar.", "Remover") == "yes":
            model_manager.remove(k)
            self._models()
            self.models_changed.emit()

    def _size(self):
        self.size.setText(f"O cache ocupa {mb(cache.size_bytes())} com prévias e análises.")

    def _clear(self):
        if ask(self, "Limpar o cache?", "Prévias e análises serão apagadas e refeitas quando necessário. Seus vídeos, projetos e exportações não são "
               "tocados." + (" Os dados do projeto aberto são mantidos." if self.keep else ""), "Limpar") == "yes":
            cache.clear(self.keep)
            self._size()


