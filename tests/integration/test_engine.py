"""Motor real: FFmpeg, encoder, decodificação e medição do resultado."""
import json
import re
import subprocess
import threading
import time

import numpy as np
import pytest

from autocut.domain.edit_plan import AudioSettings, Caption, CaptionStyle, EditPlan, Export, Segment, Timeline, Word, Zoom
from autocut.errors import AutocutError, Cancelled
from autocut.infrastructure.process_runner import CancelToken
from autocut.services import audio_processing, caption_builder, media_prepare, render_engine
from autocut.services.ffmpeg_service import ffmpeg
from autocut.services.media_probe import file_identity, probe
from autocut.services.preview_engine import FrameStream, identity_plan


def frames(path, w, h, vf="null"):
    raw = subprocess.run([ffmpeg(), "-v", "error", "-i", str(path), "-vf", f"{vf},scale={w}:{h}", "-f", "rawvideo", "-pix_fmt",
                          "bgr24", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, h, w, 3)


def audio(path):
    raw = subprocess.run([ffmpeg(), "-v", "error", "-i", str(path), "-ac", "1", "-ar", "48000", "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32)


def mk(m, segs, w=640, h=360, **kw):
    kw.setdefault("caption_style", CaptionStyle(enabled=False))
    return EditPlan(m.identity, segments=[Segment(*s) if isinstance(s, tuple) else s for s in segs],
                    export=Export(w, h, m.fps_num, m.fps_den), **kw)


def onsets(mask, rate):
    e = np.nonzero(np.diff(np.concatenate([[0], mask.astype(int)])) == 1)[0] / rate
    return [float(x) for i, x in enumerate(e) if i == 0 or x - e[i - 1] > 0.4]


def flashes_and_beeps(path, fps):
    f = frames(path, 32, 18).reshape(-1, 32 * 18 * 3).mean(1)
    a = np.abs(audio(path))
    env = np.convolve(a, np.ones(96) / 96, "same")
    return onsets(f > 180, fps), onsets(env > 0.05, 48000)


# ---------- importação ----------
def test_probe_valid(fx):
    m = probe(fx / "fala_pt.mp4")
    assert (m.width, m.height, m.fps_num, m.has_audio, m.video_codec) == (1920, 1080, 30, True, "h264")
    assert 77000 < m.duration_ms < 79000


@pytest.mark.parametrize("name", ["invalido.mp4", "vazio.mp4", "nao existe.mp4"])
def test_probe_invalid_is_friendly(fx, name):
    with pytest.raises(AutocutError) as e:
        probe(fx / name)
    assert name.split(".")[0] in e.value.message


def test_probe_rotation_vfr_noaudio(fx):
    r = probe(fx / "rotacionado.mp4")
    assert (r.width, r.height) == (360, 640) and r.rotation in (90, 270)
    assert probe(fx / "vfr.mp4").vfr
    assert not probe(fx / "sem_audio.mp4").has_audio


# ---------- sincronização ----------
@pytest.mark.parametrize("name", ["sync.mp4", "vfr.mp4", "clipe.webm"])
def test_av_sync_after_cuts(fx, tmp_path, name):
    m = probe(fx / name)
    segs = [(500, 1700), (2600, 3507), (4333, 5777), (6900, 7600)]
    r = render_engine.export(mk(m, segs, audio=AudioSettings(normalize=False)), m, tmp_path / "saída é.mp4")
    v, a = flashes_and_beeps(r["path"], 30)
    want, t = [], 0
    for x, y in segs:
        want += [(t + s - x) / 1000 for s in range(1000, 8000, 2000) if x <= s < y]
        t += y - x
    assert len(v) == len(a) == len(want) == 4
    for x, y, z in zip(v, a, want):
        assert abs(x - y) < 0.045 and abs(x - z) < 0.045, (v, a, want)


def test_sync_does_not_drift_over_many_cuts(fx, tmp_path):
    m = probe(fx / "sync.mp4")
    segs = [(s * 1000 - 233, s * 1000 + 314) for s in range(1, 24, 2)] * 6
    r = render_engine.export(mk(m, segs, 320, 180, audio=AudioSettings(normalize=False)), m, tmp_path / "d.mp4")
    v, a = flashes_and_beeps(r["path"], 30)
    assert len(v) == len(a) == 72
    assert max(abs(x - y) for x, y in zip(v, a)) < 0.045
    assert abs(v[-1] - (71 * 0.547 + 0.233)) < 0.045


# ---------- imagem ----------
def test_crop_does_not_stretch_and_blur_fits(fx, tmp_path):
    m = probe(fx / "rotacionado.mp4")
    r = render_engine.export(mk(m, [Segment(0, 1500, reframe="blur")], 1280, 720), m, tmp_path / "v.mp4")
    f = frames(r["path"], 1280, 720)[35].astype(int)                        # flash branco em 1,0–1,1 s
    r1 = f[32 * 0 + 360]
    white = np.nonzero((r1 > 235).all(1))[0]
    assert (r["width"], r["height"]) == (1280, 720)
    if white.size:
        assert abs((white[-1] - white[0] + 1) - 720 * 360 / 640) <= 6


def test_blur_width_exact(fx, tmp_path):
    m = probe(fx / "rotacionado.mp4")
    r = render_engine.export(mk(m, [Segment(900, 1500, reframe="blur")], 1280, 720), m, tmp_path / "v.mp4")
    row = frames(r["path"], 1280, 720)[4][360].astype(int)
    white = np.nonzero((row > 235).all(1))[0]
    assert abs((white[-1] - white[0] + 1) - 405) <= 6


def test_transition_zoom_caption_are_visible(fx, tmp_path):
    m = probe(fx / "sync.mp4")
    base = [(3200, 4700), (6200, 7000)]                                      # fundo muda em 6 s
    plain = frames(render_engine.export(mk(m, base), m, tmp_path / "a.mp4")["path"], 64, 36)
    p = mk(m, [base[0], Segment(*base[1], transition="crossfade", transition_ms=400)])
    f = frames(render_engine.export(p, m, tmp_path / "b.mp4")["path"], 64, 36)
    assert len(plain) - len(f) == 12
    k = Timeline(p).seg_frames(1)[0] + 6
    c0, c1, mid = f[10].mean((0, 1)), f[-5].mean((0, 1)), f[k].mean((0, 1))
    assert np.allclose(mid, (c0 + c1) / 2, atol=6)
    g = probe(fx / "fala_pt.mp4")
    z = mk(g, [Segment(15000, 17000, zooms=[Zoom(15300, 16700, 1.3)])])
    z.captions = [Caption("AÇÃO já", 15500, 16500, [Word("AÇÃO", 15500, 15900), Word("já", 16000, 16500)])]
    n = mk(g, [(15000, 17000)])
    fz = frames(render_engine.export(z, g, tmp_path / "z.mp4")["path"], 320, 180).astype(int)
    fn = frames(render_engine.export(n, g, tmp_path / "n.mp4")["path"], 320, 180).astype(int)
    assert np.abs(fz[3] - fn[3]).mean() < 1.5 < np.abs(fz[30] - fn[30]).mean()
    z.segments[0].zooms, z.caption_style.enabled = [], True
    fc = frames(render_engine.export(z, g, tmp_path / "c.mp4")["path"], 320, 180).astype(int)
    d = np.abs(fc - fn).max(3)
    assert d[30, 140:170].max() > 80 and d[5].max() < 40 and d[55].max() < 40
    assert d[30, :120].max() < 40                                            # só mexe na área da legenda


def test_preview_matches_export(fx, tmp_path):
    m = probe(fx / "fala_pt.mp4")
    p = mk(m, [Segment(13000, 15000, zooms=[Zoom(13300, 14700, 1.15)]), Segment(29000, 30500, transition="dip", transition_ms=300)],
           720, 1280, caption_style=caption_builder.style_for("destaque", True))
    p.captions = [Caption("olá mundo", 13200, 14500, [Word("olá", 13200, 13700), Word("mundo", 13800, 14500)])]
    media_prepare.prepare(m)
    out = frames(render_engine.export(p, m, tmp_path / "e.mp4")["path"], 180, 320).astype(int)
    s = FrameStream(p, m, (180, 320), proxy=True)
    i = 0
    while (f := s.next()) is not None:
        assert np.abs(f.astype(int) - out[i]).mean() < 7, i
        i += 1
    s.close()
    assert i == len(out) == Timeline(p).frames


def test_hdr_is_converted(fx, tmp_path):
    m = probe(fx / "hdr.mkv")
    assert m.hdr
    r = render_engine.export(mk(m, [(0, 2000)]), m, tmp_path / "h.mp4")
    assert probe(r["path"]).color_transfer == "bt709"


# ---------- áudio ----------
def test_loudness_and_no_clipping(fx, tmp_path):
    m = probe(fx / "fala_pt.mp4")
    r = render_engine.export(mk(m, [(1000, 12000)], 320, 180, audio=AudioSettings(target_lufs=-14)), m, tmp_path / "l.mp4")
    lufs, peak = audio_processing.measure(["-i", r["path"]])
    assert abs(lufs + 14) < 1.2 and peak < -0.5


def test_music_is_mixed_and_ducked(fx, tmp_path):
    m = probe(fx / "fala_pt.mp4")
    media_prepare.prepare(m)
    truth = json.loads((fx / "fala_pt.json").read_text("utf-8"))["frases"]
    p = mk(m, [(0, 14000)], audio=AudioSettings(music_path=str(fx / "trilha.wav"), music_volume_db=-12, voice_gain_db=-120))
    p.speech = [[t["start"], t["end"]] for t in truth[:2]]
    x = audio_processing.AudioMixer(p, m).read(0, 48000 * 14)
    rms = lambda a, b: 20 * np.log10(np.sqrt((x[int(a * 48000):int(b * 48000)] ** 2).mean()))  # noqa: E731
    assert 7 < rms(12.6, 13) - rms(3, 5) < 10 or 7 < rms(0.5, 0.9) - rms(3, 5) < 10
    assert rms(3, 5) > -60


def test_random_access_equals_linear(fx):
    m = probe(fx / "sync.mp4")
    media_prepare.prepare(m)
    p = mk(m, [(0, 1500), Segment(3000, 5000, transition="crossfade", transition_ms=300), (7000, 9000)], fade_edges_ms=200)
    x = audio_processing.AudioMixer(p, m)
    whole = x.read(0, x.length)
    parts = np.concatenate([x.read(i, 4801) for i in range(0, x.length, 4801)])
    assert whole.shape == parts.shape and np.abs(whole - parts).max() < 1e-5


# ---------- segurança dos arquivos ----------
def test_never_overwrites_and_original_untouched(fx, tmp_path):
    m = probe(fx / "sync.mp4")
    before = file_identity(fx / "sync.mp4"), (fx / "sync.mp4").stat().st_mtime_ns
    p = mk(m, [(0, 1000)])
    a = render_engine.export(p, m, tmp_path / "x.mp4", srt=True)
    b = render_engine.export(p, m, tmp_path / "x.mp4", srt=True)
    assert a["path"] != b["path"] and b["path"].endswith("x (2).mp4") and a["srt"] != b["srt"]
    with pytest.raises(AutocutError):
        render_engine.export(p, m, fx / "sync.mp4", overwrite=True)
    assert before == (file_identity(fx / "sync.mp4"), (fx / "sync.mp4").stat().st_mtime_ns)


def test_cancel_leaves_nothing_behind(fx, tmp_path):
    m = probe(fx / "fala_pt.mp4")
    media_prepare.prepare(m)
    before = file_identity(fx / "fala_pt.mp4")
    c = CancelToken()
    threading.Timer(1.5, c.cancel).start()
    t = time.time()
    with pytest.raises(Cancelled):
        render_engine.export(mk(m, [(0, 78000)], 1920, 1080), m, tmp_path / "c.mp4", c)
    assert time.time() - t < 8
    assert list(tmp_path.iterdir()) == [] and file_identity(fx / "fala_pt.mp4") == before


def test_encoder_failure_falls_back(fx, tmp_path, monkeypatch):
    m = probe(fx / "sync.mp4")
    real = render_engine.encoder_args
    monkeypatch.setattr(render_engine, "encoder_args", lambda n, b, g: ["-c:v", "inexistente"] if n == "h264_mf" else real(n, b, g))
    r = render_engine.export(mk(m, [(0, 1000)]), m, tmp_path / "f.mp4")
    assert r["encoder"] == "libopenh264" and any("falhou" in n for n in r["notes"])


def test_hardware_encoder_if_present(fx, tmp_path):
    from autocut.infrastructure.capabilities import detect
    if not detect()["encoders"]["h264_amf"]["ok"]:
        pytest.skip("sem AMF")
    m = probe(fx / "sync.mp4")
    assert render_engine.export(mk(m, [(0, 1000)]), m, tmp_path / "g.mp4", encoder="h264_amf")["encoder"] == "h264_amf"


def test_identity_plan_plays_everything(fx):
    m = probe(fx / "sem_audio.mp4")
    media_prepare.prepare(m)
    s = FrameStream(identity_plan(m), m, (160, 90), start_frame=700, proxy=True)
    n = 0
    while s.next() is not None:
        n += 1
    s.close()
    assert n == 20


def test_srt_and_ass_format():
    p = EditPlan("a" * 24, segments=[Segment(1000, 3000), Segment(5000, 8000)])
    p.captions = [Caption("Olá", 1100, 1900), Caption("coração {x}", 5500, 7000, [Word("coração", 5500, 6000), Word("{x}", 6100, 7000)])]
    srt = caption_builder.to_srt(p)
    assert "2\n00:00:02,500 --> 00:00:04,000\ncoração {x}\n" in srt
    assert re.search(r"Dialogue: 0,0:00:02.50,0:00:04.00,Default,,0,0,0,,\{\\k50\}coração", caption_builder.to_ass(p))
