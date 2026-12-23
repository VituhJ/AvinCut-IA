"""Pipeline completo com modelo real, modo offline e falhas provocadas."""
import json
import re
import subprocess
import sys
import threading
import unicodedata
from pathlib import Path

import pytest

from autocut.domain.edit_plan import EditPlan, Timeline
from autocut.domain.presets import EditSettings
from autocut.errors import AutocutError, Cancelled
from autocut.infrastructure.process_runner import CancelToken
from autocut.services import cache, edit_planner, job_manager, model_manager, project_store
from autocut.services.media_probe import probe


def words(s):
    s = "".join(c for c in unicodedata.normalize("NFD", s.lower()) if unicodedata.category(c) != "Mn")
    return re.findall(r"\w+", s)


def run(m, **kw):
    return job_manager.analyze(m, EditSettings(**kw), CancelToken(), job_manager.Reporter())


@pytest.mark.asr
def test_portuguese_transcription_and_captions(fx, model):
    m = probe(fx / "fala_pt.mp4")
    truth = json.loads((fx / "fala_pt.json").read_text("utf-8"))["frases"]
    an = run(m)
    assert an["language"] == "pt"
    got, want = words(" ".join(s["text"] for s in an["segments"])), words(" ".join(t["text"] for t in truth))
    hits = sum(w in got for w in want)
    assert hits / len(want) > 0.95 and abs(len(got) - len(want)) <= 4
    # início medido de cada frase perto do início real
    ws = [w for s in an["segments"] for w in s["words"]]
    for t in truth:
        assert min(abs(w["start"] - t["start"]) for w in ws) < 150, t
    # nenhuma fala real é cortada e as pausas longas somem
    plan = edit_planner.make_plans(an, m, EditSettings(preset="podcast", outputs="completo"))[0][0]
    for t in truth:
        lost = (t["end"] - t["start"]) - sum(max(0, min(t["end"], s.src_out) - max(t["start"], s.src_in)) for s in plan.segments)
        assert lost < 40, (t, lost)
    tl = Timeline(plan)
    assert tl.duration < m.duration_ms - 10000
    # legendas remapeadas: cada frase aparece quando é falada
    caps = tl.captions()
    for t in truth:
        at = tl.to_timeline(t["start"] + 60)
        first = words(t["text"])[0]
        assert any(c.start - 200 <= at <= c.end and first in words(c.text) for c in caps), t


def test_offline_no_socket(fx, model, tmp_path):
    """Qualquer tentativa de abrir conexão ou resolver nome derruba o processo de teste."""
    code = ("import sys\n"
            "def h(e, a):\n"
            "    if e in ('socket.connect', 'socket.getaddrinfo', 'socket.gethostbyname', 'urllib.Request'):\n"
            "        print('REDE', e, a, file=sys.stderr, flush=True); import os; os._exit(77)\n"
            "sys.addaudithook(h)\n"
            "from autocut.cli import main\n"
            "sys.exit(main(sys.argv[1:]))\n")
    c = cache.media_dir(probe(fx / "clipe.webm").identity)
    for f in c.glob("*.json"):
        f.unlink()
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", code, "edit", str(fx / "fala_pt.mp4"), "--preset", "shorts", "--shorts", "1",
                        "--res", "720", "--perf", "economico", "--out", str(tmp_path)], capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert r.returncode == 0, r.stderr[-800:]
    assert "REDE" not in r.stderr and list(tmp_path.glob("*.mp4"))


@pytest.mark.parametrize("name,preset", [("sem_audio.mp4", "vlog"), ("jogo.mp4", "gaming"), ("vfr.mp4", "padrao"), ("rotacionado.mp4", "cinema")])
def test_difficult_media_still_edits_and_exports(fx, tmp_path, name, preset):
    m = probe(fx / name)
    r = job_manager.auto_edit(m, EditSettings(preset=preset, outputs="ambos", shorts_count=1, shorts_min_ms=5000, shorts_max_ms=9000,
                                              resolution=720), CancelToken(), job_manager.Reporter())
    assert r["plans"]
    out = job_manager.export_many([{"plan": p, "dest": str(tmp_path / f"{i}.mp4")} for i, p in enumerate(r["plans"])], m, CancelToken(),
                                  job_manager.Reporter())
    assert all(Path(o["path"]).stat().st_size > 5000 for o in out)
    if name == "sem_audio.mp4":
        assert out[0]["audio_codec"] == "" and any("não tem áudio" in n for n in r["report"]["notes"])
    if name == "jogo.mp4":
        p = EditPlan.from_dict(r["plans"][0])
        gone = [(a.src_out, b.src_in) for a, b in zip(p.segments, p.segments[1:])]
        assert len(gone) == 1 and 24000 <= gone[0][0] <= 24700 and 33500 <= gone[0][1] <= 34000   # só o trecho morto


def test_broken_model_is_reported_and_editing_continues(fx, model, monkeypatch, tmp_path):
    m = probe(fx / "fala_pt.mp4")
    (tmp_path / "model.bin").write_bytes(b"lixo" * 1000)
    monkeypatch.setattr(model_manager, "model_path", lambda k: tmp_path)
    monkeypatch.setattr(model_manager, "best_installed", lambda k: "small")
    r = job_manager.auto_edit(m, EditSettings(language="en", outputs="completo"), CancelToken(), job_manager.Reporter())
    assert any("modelo de transcrição" in n for n in r["report"]["notes"])
    assert EditPlan.from_dict(r["plans"][0]).segments


def test_import_rejects_tampered_model(tmp_path):
    with pytest.raises(AutocutError):
        model_manager.import_folder(tmp_path)
    m = model_manager.spec("tiny")
    with open(tmp_path / "model.bin", "wb") as f:
        f.truncate(m["files"][0]["size"])
    for x in m["files"][1:]:
        (tmp_path / x["name"]).write_bytes(b"x")
    with pytest.raises(AutocutError) as e:
        model_manager.import_folder(tmp_path)
    assert "diferente" in e.value.message and not model_manager.installed("tiny")


def test_cancel_during_analysis(fx):
    m = probe(fx / "jogo.mp4")
    for f in cache.media_dir(m.identity).iterdir():
        f.unlink()
    cache.media_dir(m.identity)
    c = CancelToken()
    threading.Timer(0.8, c.cancel).start()
    with pytest.raises(Cancelled):
        job_manager.auto_edit(m, EditSettings(), c, job_manager.Reporter())
    assert not list(cache.media_dir(m.identity).glob("tmp_*"))


def test_project_roundtrip_and_corruption(fx, tmp_path):
    from autocut.domain.project import Project
    m = probe(fx / "sync.mp4")
    plans, _ = edit_planner.make_plans(dict(speech=[], energy=[], segments=[], scenes=[], motion=[1.0] * 240, faces=[]), m, EditSettings())
    pr = Project("Projeto é ção", m, EditSettings(preset="gaming"), plans, plans[0].id)
    f = tmp_path / "pasta com espaço" / "projeto ção.autocut"
    project_store.save(pr, f)
    assert project_store.load(f).to_dict() == pr.to_dict()
    assert [x.name for x in f.parent.iterdir()] == [f.name]
    f.write_text(f.read_text("utf-8")[:200], "utf-8")
    with pytest.raises(AutocutError):
        project_store.load(f)


def test_cache_clear_only_touches_own_folders(monkeypatch, tmp_path):
    monkeypatch.setenv("AUTOCUT_HOME", str(tmp_path))
    d = cache.media_dir("a" * 24)
    (d / "proxy.mp4").write_bytes(b"1")
    other = tmp_path / "cache" / "coisa do usuario"
    other.mkdir()
    (other / "x").write_text("x")
    assert cache.clear() == 1 and (other / "x").exists() and not d.exists()
