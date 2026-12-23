"""Converte a análise e o perfil em EditPlans. Aqui não há acesso a mídia nem a FFmpeg."""
from __future__ import annotations

import numpy as np

from ..domain.edit_plan import AudioSettings, EditPlan, Export, Segment, Timeline, Zoom
from ..domain.media import MediaInfo
from ..domain.presets import EditSettings, Preset, output_size
from . import caption_builder, face_tracking
from .highlight_scoring import Signals, candidates, sentences
from .vad_service import merge


# Diferença média de cinza entre quadros; 0,08 separa imagem congelada de movimento lento.
MOTION_MIN = 0.08


def speech_intervals(an: dict) -> list[list[int]]:
    """Fala = VAD ∪ palavras transcritas, para nunca cortar dentro de uma palavra."""
    iv = [list(x) for x in an.get("speech", [])]
    for s in an.get("segments", []):
        iv += [[w["start"], w["end"]] for w in s["words"] if w["end"] > w["start"] and w["end"] - w["start"] < 2500]
    return merge(iv, 40)


def _runs(mask: np.ndarray, hop: int) -> list[list[int]]:
    d = np.diff(np.concatenate([[0], mask.astype(np.int8), [0]]))
    return [[int(a) * hop, int(b) * hop] for a, b in zip(np.nonzero(d == 1)[0], np.nonzero(d == -1)[0])]


def keep_intervals(an: dict, p: Preset, duration: int, notes: list[str] | None = None) -> list[list[int]]:
    notes = notes if notes is not None else []
    whole = [[0, duration]]
    if p.silence == "nao":
        return whole
    speech = speech_intervals(an)
    energy = np.asarray(an.get("energy", []), float)
    motion = np.asarray(an.get("motion", []), float)
    if energy.size == 0:
        notes.append("Vídeo sem áudio: nenhuma pausa foi removida.")
        return whole
    mode = p.silence
    if not speech and mode == "fala":
        mode = "morto"
        notes.append("Nenhuma fala detectada: só trechos silenciosos e parados foram removidos.")
    t = np.arange(energy.size) * 50
    level = float(np.median([energy[a // 50:b // 50 + 1].mean() for a, b in speech])) if speech else \
        float(np.percentile(energy, 80))
    if mode == "fala":
        # Risadas, aplausos e reações quase tão altas quanto a fala também ficam.
        active = [r for r in _runs(energy > level - 6, 50) if r[1] - r[0] >= 250]
    else:
        mv = np.interp(t, np.arange(motion.size) * 100, motion) if motion.size else np.full(energy.size, 9.0)
        alive = (energy > max(-48.0, level - 24)) | (mv > MOTION_MIN)
        active = [r for r in _runs(alive, 50) if r[1] - r[0] >= 150]
    keep = merge([*map(list, speech), *active], 0)
    if not keep:
        notes.append("O vídeo parece totalmente silencioso e parado; nada foi removido.")
        return whole
    out: list[list[int]] = []
    pos = 0
    pad_out = 0
    for a, b in [*keep, [duration, duration]]:
        gap = a - pos
        if gap >= p.min_pause_ms and gap - (p.pad_after_ms if pos else 0) - p.pad_before_ms >= max(150, p.merge_gap_ms):
            s, e = pos + (pad_out if pos else 0), a - (p.pad_before_ms if a < duration else 0)
            out.append([s, e])
        pos, pad_out = max(pos, b), p.pad_after_ms
    res, cur = [], 0
    for s, e in out:                      # complemento dos trechos removidos
        if s > cur:
            res.append([cur, s])
        cur = e
    if cur < duration:
        res.append([cur, duration])
    return [r for r in res if r[1] - r[0] >= 100] or whole


def snap_scenes(iv: list[list[int]], scenes: list[int], speech: list[list[int]], reach: int = 300, duration: int | None = None) -> list[list[int]]:
    """Evita quadros soltos da cena vizinha: leva a borda até o corte de cena próximo, sem tocar na fala."""
    out = []
    for a, b in iv:
        # Só mova uma borda até a cena mais próxima, dentro do alcance original.
        left = min((s for s in scenes if a < s <= a + reach), default=a) if a else a
        right = max((s for s in scenes if b - reach <= s < b), default=b) if b != duration else b
        if any(x < left and y > a for x, y in speech):
            left = a
        if any(x < b and y > right for x, y in speech):
            right = b
        out.append([left, right] if right - left >= 100 else [a, b])
    return out


def _clip(iv: list[list[int]], a: int, b: int) -> list[list[int]]:
    return [[max(a, x), min(b, y)] for x, y in iv if min(b, y) - max(a, x) >= 100]


def _fit_target(iv: list[list[int]], an: dict, target: int, weights: dict) -> list[list[int]]:
    """Reduz à duração pedida escolhendo os blocos de maior nota, na ordem original."""
    if target <= 0 or sum(b - a for a, b in iv) <= target:
        return iv
    from .highlight_scoring import score
    sig = Signals(an)
    sents = sentences(an.get("segments", []))
    marks = sorted({s["start"] - 100 for s in sents} | set(an.get("scenes", [])))
    inside_speech = [(s["start"], s["end"]) for s in sents]
    blocks = []
    for a, b in iv:
        cuts, last = [a], a
        for m in marks:
            if last + 2500 < m < b - 1500 and not any(x < m < y for x, y in inside_speech):
                cuts.append(m)
                last = m
        cuts.append(b)
        for x, y in zip(cuts, cuts[1:]):
            if y - x > 15000 and not any(s[0] < y and s[1] > x for s in inside_speech):
                n = (y - x) // 8000 + 1
                blocks += [[x + (y - x) * k // n, x + (y - x) * (k + 1) // n] for k in range(n)]
            else:
                blocks.append([x, y])
    ranked = sorted(blocks, key=lambda r: -score(sig, r[0], r[1], [s for s in sents if s["start"] >= r[0] - 150
                                                                 and s["end"] <= r[1] + 150], weights)[0])
    chosen, total = [], 0
    for r in ranked:
        d = r[1] - r[0]
        if total + d <= target * 1.03:
            chosen.append(r)
            total += d
    if not chosen:
        r = ranked[0]
        chosen = [[r[0], min(r[1], r[0] + target)]]
    return merge(chosen, 0)


def _segments(iv: list[list[int]], p: Preset) -> list[Segment]:
    out: list[Segment] = []
    for a, b in iv:
        s = Segment(int(a), int(b), reason="Início" if not out else
                    f"Removidos {(a - out[-1].src_out) / 1000:.1f} s antes deste trecho")
        if out and p.transition != "cut" and a - out[-1].src_out >= p.transition_min_gap_ms:
            ms = min(p.transition_ms, (b - a) // 3, out[-1].duration // 3)
            if ms >= 80:
                s.transition, s.transition_ms = p.transition, int(ms)
        out.append(s)
    return out


def _add_zooms(plan: EditPlan, an: dict, p: Preset):
    """Ênfases nos picos de energia/movimento, com espaçamento mínimo entre elas."""
    if not p.zoom:
        return 0
    e = Signals(an)
    en, mo = e.energy, e.motion
    if en.size == 0 and mo.size == 0:
        return 0
    n = max(en.size * 50, mo.size * 100)
    t = np.arange(0, n, 100)
    sig = np.zeros(t.size)
    if en.size:
        sig += np.interp(t, np.arange(en.size) * 50, en)
    if mo.size:
        sig += 0.5 * np.interp(t, np.arange(mo.size) * 100, mo)
    sig = np.convolve(sig, np.ones(5) / 5, "same")
    floor = np.percentile(sig, 85)
    tl = Timeline(plan)
    starts = [x["start"] for x in sentences(an.get("segments", []))]
    done: list[int] = []
    for i in np.argsort(-sig, kind="stable"):
        if sig[i] < floor or sig[i] <= 0.2:
            break
        c = int(t[i])
        near = [s for s in starts if 0 <= c - s < 1500]     # começa junto da frase, se houver
        a = near[-1] if near else c - 250
        seg = next((s for s in plan.segments if s.src_in <= a < s.src_out), None)
        if not seg:
            continue
        b = min(a + p.zoom_len_ms, seg.src_out)
        if b - a < 700:
            continue
        pos = tl.to_timeline(a)
        if pos is None or any(abs(pos - x) < p.zoom_every_ms for x in done):
            continue
        faces = next((f for ts, f in an.get("faces", []) if ts >= a), [])
        f = face_tracking.pick(faces, None)
        seg.zooms.append(Zoom(int(a), int(b), p.zoom_scale, f[0] if f else 0.5, f[1] if f else 0.5))
        done.append(pos)
    for s in plan.segments:
        s.zooms.sort(key=lambda z: z.start)
    return len(done)


def _reframe(plan: EditPlan, an: dict, m: MediaInfo, p: Preset, notes: list[str]):
    e = plan.export
    src, out = m.width / m.height, e.width / e.height
    if abs(src - out) / out < 0.02:
        return "original"
    if out > src:                               # fonte mais estreita que a saída: nunca corta cabeça
        for s in plan.segments:
            s.reframe = "blur"
        return "fundo desfocado"
    a, b = plan.segments[0].src_in, plan.segments[-1].src_out
    path, conf = face_tracking.crop_path(an.get("faces", []), an.get("scenes", []), a, b, out / src)
    if conf >= 0.35:
        plan.crop_path = path
        return f"rosto acompanhado ({conf:.0%} do tempo)"
    for s in plan.segments:
        s.reframe = p.no_face
    notes.append("Sem rosto confiável para acompanhar; usado " +
                 ("fundo desfocado." if p.no_face == "blur" else "recorte central."))
    return "fundo desfocado" if p.no_face == "blur" else "centralizado"


def _finish(plan: EditPlan, an: dict, m: MediaInfo, p: Preset, st: EditSettings, notes: list[str], original: int):
    e = plan.export
    vertical = e.height > e.width
    plan.audio = AudioSettings(target_lufs=p.lufs, denoise=p.denoise and m.has_audio, music_path=st.music_path,
                               music_volume_db=st.music_volume_db)
    plan.color, plan.fade_edges_ms = p.color, p.fade_edges_ms
    a, b = plan.segments[0].src_in, plan.segments[-1].src_out
    plan.speech = [s for s in speech_intervals(an) if s[1] > a and s[0] < b]
    how = _reframe(plan, an, m, p, notes)
    zooms = _add_zooms(plan, an, p)
    plan.caption_style = caption_builder.style_for(p.caption_style, vertical)
    segs = [s for s in an.get("segments", []) if s["end"] > a and s["start"] < b]
    plan.captions = [c for c in caption_builder.build(segs, p.caption_style, vertical) if c.end > a and c.start < b]
    plan.caption_style.enabled = p.captions and bool(plan.captions)
    tl = Timeline(plan)
    plan.info.update(original_ms=original, final_ms=tl.duration, removed_ms=max(0, original - sum(s.duration for s in plan.segments)),
                     cuts=len(plan.segments) - 1, zooms=zooms, transitions=sum(o > 0 for o in tl.overlap),
                     captions=len(tl.captions()) if plan.caption_style.enabled else 0, framing=how, notes=notes)
    plan.validate()
    return plan


def _export(m: MediaInfo, st: EditSettings, aspect: str) -> Export:
    w, h = output_size(aspect, st.resolution)
    num, den = (m.fps_num, m.fps_den) if not st.fps else (min(60, st.fps), 1)
    return Export(w, h, num, den, st.quality)


def make_plans(an: dict, m: MediaInfo, st: EditSettings) -> tuple[list[EditPlan], list[str]]:
    p = st.resolved()
    notes: list[str] = []
    d = m.duration_ms
    speech = speech_intervals(an)
    keep = keep_intervals(an, p, d, notes)
    if st.trim_edges_only:
        keep = [[keep[0][0], keep[-1][1]]]
    if keep != [[0, d]]:
        keep = snap_scenes(keep, an.get("scenes", []), speech, duration=d)
    plans: list[EditPlan] = []
    if p.outputs in ("completo", "ambos"):
        iv = _fit_target(keep, an, st.target_ms, p.weights)
        n = list(notes)
        plan = EditPlan(m.identity, "Vídeo completo", "full", p.key, _segments(iv, p), export=_export(m, st, st.aspect))
        plans.append(_finish(plan, an, m, p, st, n, d))
    if p.outputs in ("shorts", "ambos"):
        lo, hi = st.shorts_min_ms, st.shorts_max_ms
        if p.outputs == "ambos" and d < lo * 1.5:
            notes.append("Vídeo curto demais para gerar Shorts separados.")
        else:
            total = sum(b - a for a, b in keep)
            if total < lo:                       # vídeo menor que o mínimo: aproveita o que existe
                lo = max(1000, int(total * 0.6))
            arr = np.array(keep)

            def kept(a, b):
                return int(np.maximum(0, np.minimum(arr[:, 1], b) - np.maximum(arr[:, 0], a)).sum())
            for i, c in enumerate(candidates(an, d, p.weights, lo, hi, st.shorts_count, kept), 1):
                iv = snap_scenes(_clip(keep, c["start"], c["end"]), an.get("scenes", []), speech)
                if not iv:
                    continue
                n = []
                plan = EditPlan(m.identity, f"Short {i}", "short", p.key, _segments(iv, p),
                                export=_export(m, st, st.shorts_aspect),
                                info={k: c[k] for k in ("score", "reasons", "parts", "text", "title")} | {"status": "sugerido"})
                plans.append(_finish(plan, an, m, p, st, n, c["end"] - c["start"]))
    if not plans:
        plan = EditPlan(m.identity, "Vídeo completo", "full", p.key, _segments(keep, p), export=_export(m, st, st.aspect))
        plans.append(_finish(plan, an, m, p, st, list(notes), d))
    return plans, notes
