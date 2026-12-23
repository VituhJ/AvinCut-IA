from fractions import Fraction

import numpy as np
import pytest

from autocut.domain.edit_plan import Timeline
from autocut.domain.media import MediaInfo
from autocut.domain.presets import PRESETS, EditSettings, output_size
from autocut.services import caption_builder, edit_planner, face_tracking, highlight_scoring
from autocut.services.media_probe import project_fps
from autocut.services.scene_detection import find_cuts
from autocut.services.transcription import snap_words

TXT = ["Você sabia que o segredo está no começo?", "Eu vou mostrar como funciona na prática hoje.",
       "O segundo ponto trata da iluminação correta.", "Grave sempre perto da janela durante o dia.",
       "Agora vamos falar sobre a música de fundo.", "Ela precisa ficar baixa para não atrapalhar.",
       "Por fim, revise tudo antes de publicar.", "Conte nos comentários o que você achou!"]


def media(d=80000, audio=True, w=1920, h=1080):
    return MediaInfo("x.mp4", "a" * 24, 1, d, w, h, 30, 1, False, 0, "h264", "yuv420p", "", "", "mp4", audio)


def analysis(d=80000, gap=3000):
    """8 frases; pausa alternada curta (400 ms) e longa (`gap`)."""
    segs, speech, t = [], [], 1500
    for i, s in enumerate(TXT):
        ws = []
        for w in s.split():
            ws.append({"text": w, "start": t, "end": t + 380, "p": 1})
            t += 400
        segs.append({"text": s, "start": ws[0]["start"], "end": ws[-1]["end"], "words": ws})
        speech.append([ws[0]["start"], ws[-1]["end"]])
        t += 400 if i % 2 == 0 else gap
    e = np.full(d // 50, -70.0)
    for a, b in speech:
        e[a // 50:b // 50] = -20 + 5 * np.sin(np.arange(b // 50 - a // 50) / 7)
    m = np.full(d // 100, 1.0) + np.sin(np.arange(d // 100) / 9)
    return dict(segments=segs, speech=speech, energy=e.tolist(), motion=m.tolist(), scenes=[20000, 30000],
                faces=[[t, [[0.3 if t < 20000 else 0.7, 0.4, 0.1, 0.2, 0.9]]] for t in range(0, d, 250)])


def test_silence_removed_and_every_word_kept():
    an, m = analysis(), media()
    for key in PRESETS:
        p = EditSettings(preset=key).resolved()
        keep = edit_planner.keep_intervals(an, p, m.duration_ms)
        for s in an["segments"]:
            for w in s["words"]:
                assert any(a <= w["start"] and w["end"] <= b for a, b in keep), (key, w)
    p = EditSettings(preset="podcast").resolved()
    keep = edit_planner.keep_intervals(an, p, m.duration_ms)
    assert sum(b - a for a, b in keep) < 45000
    first = an["speech"][0][0]
    assert keep[0][0] == first - p.pad_before_ms                      # margem antes
    assert keep[0][1] == an["speech"][1][1] + p.pad_after_ms          # pausa curta preservada, margem depois


def test_gaming_does_not_cut_moving_gameplay_without_voice():
    d = 60000
    an = dict(segments=[], speech=[], scenes=[], faces=[], energy=[-70.0] * (d // 50),
              motion=[1.0] * 300 + [0.0] * 200 + [1.0] * 100)
    keep = edit_planner.keep_intervals(an, EditSettings(preset="gaming").resolved(), d)
    assert keep[0][0] == 0 and keep[-1][1] == d and len(keep) == 2
    assert 18000 < keep[1][0] - keep[0][1] < 20000


def test_silence_removal_can_be_disabled_and_no_audio():
    m = media()
    st = EditSettings(remove_silence=False)
    assert edit_planner.keep_intervals(analysis(), st.resolved(), m.duration_ms) == [[0, m.duration_ms]]
    notes = []
    an = dict(segments=[], speech=[], energy=[], motion=[0.0] * 800, scenes=[], faces=[])
    assert edit_planner.keep_intervals(an, EditSettings().resolved(), 80000, notes) == [[0, 80000]] and notes


def test_presets_produce_different_plans():
    an, m, seen = analysis(), media(), {}
    for key in PRESETS:
        plans, _ = edit_planner.make_plans(an, m, EditSettings(preset=key, shorts_min_ms=8000, shorts_max_ms=20000))
        p = plans[0]
        seen[key] = (p.mode, len(p.segments), Timeline(p).duration, p.info["zooms"], p.info["transitions"], p.color,
                     p.caption_style.preset, p.caption_style.enabled, p.audio.target_lufs, p.audio.denoise)
    assert len(set(seen.values())) == len(PRESETS), seen
    assert seen["shorts"][0] == "short" and seen["padrao"][0] == "full"


def test_full_and_shorts_are_distinct_and_explained():
    plans, _ = edit_planner.make_plans(analysis(), media(), EditSettings(outputs="ambos", shorts_min_ms=8000, shorts_max_ms=20000))
    full, shorts = plans[0], plans[1:]
    assert full.mode == "full" and shorts and all(s.mode == "short" for s in shorts)
    assert (full.export.width, full.export.height) == (1920, 1080)
    order = [s.src_in for s in full.segments]
    assert order == sorted(order)
    spans = []
    for s in shorts:
        assert (s.export.width, s.export.height) == (1080, 1920)
        assert s.info["reasons"] and 0 <= s.info["score"] <= 100
        assert 7000 <= Timeline(s).duration <= 21500
        assert s.crop_path and s.info["framing"].startswith("rosto")
        spans.append((s.segments[0].src_in, s.segments[-1].src_out))
    spans.sort()
    assert all(a[1] <= b[0] + 3000 for a, b in zip(spans, spans[1:]))


def test_target_duration():
    plans, _ = edit_planner.make_plans(analysis(), media(), EditSettings(outputs="completo", target_ms=15000))
    assert 6000 < Timeline(plans[0]).duration <= 16000


def test_zoom_frequency_and_toggle():
    st = EditSettings(preset="gaming", outputs="completo", intensity="alta")
    p = edit_planner.make_plans(analysis(), media(), st)[0][0]
    tl = Timeline(p)
    z = sorted(tl.to_timeline(z.start) for s in p.segments for z in s.zooms)
    assert z and all(b - a >= st.resolved().zoom_every_ms for a, b in zip(z, z[1:]))
    st.zoom = False
    assert not any(s.zooms for s in edit_planner.make_plans(analysis(), media(), st)[0][0].segments)


def test_repetition_and_weak_start_penalised():
    an = analysis()
    sig = highlight_scoring.Signals(an)
    w = PRESETS["shorts"].weights
    s = lambda t: [{"text": t, "start": 1500, "end": 9000, "complete": True}]  # noqa: E731
    good = highlight_scoring.score(sig, 1500, 9000, s("Como gravar vídeos melhores em casa com pouca luz?"), w)[0]
    weak = highlight_scoring.score(sig, 1500, 9000, s("e aí tipo gravar vídeos melhores em casa com luz"), w)[0]
    rep = highlight_scoring.score(sig, 1500, 9000, s("Como gravar? " + "gravar vídeo " * 20), w)[0]
    assert good > weak and good > rep


def test_crop_path_jumps_on_scene_and_stays_inside():
    an = analysis()
    keys, conf = face_tracking.crop_path(an["faces"], [20000], 0, 40000, 0.316)
    assert conf > 0.9 and len(keys) == 2 and keys[1].t == 20000 and keys[1].cut
    assert face_tracking.cx_at(keys, 19999) == pytest.approx(0.3) and face_tracking.cx_at(keys, 20000) == pytest.approx(0.7)
    assert face_tracking.crop_path([[t, []] for t in range(0, 9000, 250)], [], 0, 9000, 0.3)[1] == 0


def test_captions_balanced_with_word_times():
    an = analysis()
    for style, cfg in caption_builder.STYLES.items():
        caps = caption_builder.build(an["segments"], style, True)
        assert all(len(c.words) <= cfg["words"] for c in caps)
        assert all(a.end <= b.start for a, b in zip(caps, caps[1:]))
        assert " ".join(c.text for c in caps) == " ".join(TXT)
    one = caption_builder.build([{"text": "sem palavras", "start": 0, "end": 900, "words": []}], "destaque", True)
    assert one[0].words == []


def test_word_snapping():
    w = snap_words([{"text": "a", "start": 25200, "end": 28950}, {"text": "b", "start": 28960, "end": 29300}],
                   [[24000, 25300], [28810, 31000]])
    assert w[0]["start"] == 28780 and w[1]["start"] == 28960


def test_sentence_start_moves_after_pause():
    w = [{"text": t, "start": a, "end": b} for t, a, b in
         [("boca.", 24840, 25200), ("A", 25200, 25550), ("segunda", 28890, 29370)]]
    snap_words(w, [[21090, 25470], [28834, 32638]])
    assert w[0]["end"] <= 25480 and w[1]["start"] == 28834 and w[1]["end"] <= w[2]["start"] < 29370


def test_scene_cut_vs_motion():
    d = np.full(300, 6.0)
    d[100], d[200] = 60, 45
    assert find_cuts(d, 30) == [3333, 6667]
    assert find_cuts(np.full(300, 20.0), 30) == []


def test_fps_and_sizes():
    F = Fraction
    assert project_fps(F(30000, 1001), F(30000, 1001)) == (F(30000, 1001), False)
    assert project_fps(F(2997, 100), F(90000))[1]
    assert project_fps(F(120), F(120))[0] == 60
    assert project_fps(F(13), F(30)) == (F(30), True)
    assert output_size("9:16", 720) == (720, 1280) and output_size("1:1", 1080) == (1080, 1080)


def test_snap_to_scene_without_touching_speech():
    f = edit_planner.snap_scenes
    assert f([[1000, 5000]], [1080, 4900], [[1200, 4800]]) == [[1080, 4900]]
    assert f([[1000, 5000]], [1300], [[1200, 4800]]) == [[1000, 5000]]



def test_trim_edges_retains_internal_pauses_and_saved_choice():
    st = EditSettings.from_dict(EditSettings(outputs="completo", trim_edges_only=True).to_dict())
    an, m = analysis(), media()
    plan = edit_planner.make_plans(an, m, st)[0][0]
    assert len(plan.segments) == 1
    segment = plan.segments[0]
    assert 0 < segment.src_in < an["speech"][0][0]
    assert an["speech"][-1][1] < segment.src_out < m.duration_ms


def test_nearby_scene_changes_cannot_chain_or_erase_clip():
    snap = edit_planner.snap_scenes
    assert snap([[1000, 5000]], [1100, 1300, 1550], []) == [[1100, 5000]]
    assert snap([[1000, 1250]], [1100, 1130], []) == [[1000, 1250]]
