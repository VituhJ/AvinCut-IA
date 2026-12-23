"""Fluxo de aceite pela interface real (janela, worker separado e arquivos exportados)."""
import subprocess
import sys
import time

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QEventLoop, Qt, QTimer  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from autocut.domain.edit_plan import Timeline  # noqa: E402
from autocut.infrastructure import database  # noqa: E402
from autocut.services import project_store  # noqa: E402
from autocut.services.media_probe import file_identity, probe  # noqa: E402


def spin(ms):
    e = QEventLoop()
    QTimer.singleShot(ms, e.quit)
    e.exec()


def until(c, t=60):
    t0 = time.time()
    while not c():
        assert time.time() - t0 < t, "tempo esgotado"
        spin(20)


@pytest.fixture(scope="module")
def app():
    a = QApplication.instance()
    if not isinstance(a, QApplication):
        if a is not None:
            pytest.skip("rode test_ui.py em um processo próprio")
        a = QApplication([])
    from autocut.ui.theme import theme
    theme.apply(a)
    return a


@pytest.fixture
def win(app, monkeypatch):
    from autocut.ui.windows import main_window as mw
    monkeypatch.setattr(mw, "error", lambda p, m, d="": errors.append((m, d)))
    errors = []
    w = mw.MainWindow()
    w.errors = errors
    w.vol.setValue(0)
    w.resize(1366, 728)
    w.show()
    yield w
    w.dirty = False
    w.worker.cancel()
    until(lambda: not w.worker.busy, 10)
    w.close()


def open_and_edit(w, f, preset=2):
    w.import_video(str(f))
    until(lambda: w.project)
    w.left.presets.button(preset).click()
    w.left.outputs.group.button(2).click()
    w.left.btn.click()
    until(lambda: w.project.plans or w.errors, 240)
    assert not w.errors, w.errors


@pytest.mark.asr
def test_end_to_end(win, fx, model, tmp_path, monkeypatch):
    from autocut.ui.windows import main_window as mw
    w = win
    src = file_identity(fx / "fala_pt.mp4")
    gaps, last = [], [time.perf_counter()]
    t = QTimer(interval=10)
    t.timeout.connect(lambda: (gaps.append(time.perf_counter() - last[0]), last.__setitem__(0, time.perf_counter())))
    t.start()
    open_and_edit(w, fx / "fala_pt.mp4")
    t.stop()
    print("maior pausa da interface (ms):", round(max(gaps) * 1000))
    assert max(gaps) < 0.6
    plan = w.plan()
    assert plan.mode == "full" and any(p.mode == "short" for p in w.project.plans)
    # revisar: tocar, dividir, remover, desfazer e refazer pelo teclado
    w.view.setFocus()
    QTest.keyClick(w, Qt.Key.Key_Space)
    until(lambda: w.pos > 1200, 10)
    QTest.keyClick(w, Qt.Key.Key_Space)
    n, d0 = len(plan.segments), Timeline(plan).duration
    w.seek(3000)
    QTest.keyClick(w, Qt.Key.Key_S)
    assert len(w.plan().segments) == n + 1
    w._select_segment(w.plan().segments[0].id)
    QTest.keyClick(w, Qt.Key.Key_Delete)
    d1 = Timeline(w.plan()).duration
    assert abs(d0 - d1 - 3000) <= 40
    w.undo()
    assert Timeline(w.plan()).duration == d0
    w.redo()
    # editar uma legenda
    c = w.tlv.caps[2]
    w._select_caption(c.id)
    w.insp.text.setPlainText("Legenda revisada: ação!")
    w.insp.text.committed.emit(w.insp.text.toPlainText())
    assert next(x for x in w.plan().captions if x.id == c.id).text == "Legenda revisada: ação!"
    # exportar completo 1080p e um Short vertical
    short = next(p for p in w.project.plans if p.mode == "short")
    w.clip_status(short.id, "confirmado")
    until(lambda: next(p for p in w.project.plans if p.id == short.id).info["status"] == "confirmado")
    w.choose_plan(plan.id)
    spin(50)
    results = []

    class Dlg(mw.ExportDialog):
        def exec(self):
            self.folder.setText(str(tmp_path / "saída final"))
            self.srt.setChecked(True)
            assert [x.isChecked() for x in self.checks].count(True) == 2
            return True
    monkeypatch.setattr(mw, "ExportDialog", Dlg)
    monkeypatch.setattr(mw, "ResultDialog", lambda p, r: type("R", (), {"exec": lambda s: results.extend(r)})())
    w.export()
    until(lambda: results or w.errors, 90)
    assert not w.errors, w.errors
    assert {(r["width"], r["height"]) for r in results} == {(1920, 1080), (1080, 1920)}
    for r in results:
        m = probe(r["path"])
        p = next(p for p in w.project.plans if (p.mode == "short") == (m.height > m.width) and (p.id in (plan.id, short.id)))
        assert abs(m.duration_ms - Timeline(p).duration) < 100
    assert "Legenda revisada: ação!" in open(next(r["srt"] for r in results if r["width"] == 1920), encoding="utf-8-sig").read()
    assert file_identity(fx / "fala_pt.mp4") == src
    # salvar, fechar e reabrir
    f = tmp_path / "meu projeto ção.autocut"
    assert w._save_to(f)
    before = w.project.to_dict()
    w.go_home()
    assert w.project is None
    w.open_path(str(f))
    assert w.project.to_dict() == before


def test_cancel_keeps_state(win, fx):
    from autocut.services import cache
    m = probe(fx / "jogo.mp4")
    for f in cache.media_dir(m.identity).glob("*.*"):
        if f.name != cache.MARK:
            f.unlink()
    win.import_video(str(fx / "jogo.mp4"))
    until(lambda: win.project and win.worker.busy)
    win.left.btn.click()
    until(lambda: win.worker.kind() == "edit")
    spin(600)
    win.s_cancel.click()
    until(lambda: not win.worker.busy, 10)
    assert win.project.plans == [] and "Cancelado" in win.s_label.text()


def test_crash_recovery(app, fx, tmp_path):
    code = ("import os, sys, time\nfrom PySide6.QtWidgets import QApplication\napp = QApplication([])\n"
            "from autocut.ui.windows.main_window import MainWindow\nfrom autocut.domain.project import Project\n"
            "from autocut.services.media_probe import probe\nw = MainWindow()\n"
            "w._open(Project('Queda', probe(sys.argv[1])), None, True)\nw._autosave()\nos._exit(9)\n")
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", code, str(fx / "sync.mp4")], timeout=60)
    assert r.returncode == 9
    s = [x for x in database.crashed_sessions() if x[1] == "Queda"]
    assert s
    pr = project_store.load(s[0][2])
    assert pr.name == "Queda" and pr.media.width == 640
    database.close_session(s[0][0])

def test_update_button_retries_and_opens_release_download(win, monkeypatch):
    from autocut.services import updates
    from autocut.ui.windows.start_page import QDesktopServices

    def offline():
        raise OSError("offline")

    button = win.start.update_button
    monkeypatch.setattr(updates, "check", offline)
    button.click()
    until(button.isEnabled)
    assert "Não foi possível" in win.start.version_label.text()
    url = updates.RELEASES + "/download/v0.9.0/AvinCut-IA-0.9.0-Setup.exe"
    monkeypatch.setattr(updates, "check", lambda: ("0.9.0", url))
    button.click()
    until(button.isEnabled)
    assert button.text() == "Atualizar para 0.9.0"
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda u: opened.append(u.toString()) or True)
    button.click()
    assert opened == [url]
