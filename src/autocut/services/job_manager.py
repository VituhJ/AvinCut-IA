"""Etapas de análise com cache por estágio e execução dos trabalhos do worker."""
import logging
import time
from pathlib import Path

from ..domain.edit_plan import EditPlan
from ..domain.jobs import JobState
from ..domain.media import MediaInfo
from ..domain.presets import EditSettings
from ..errors import AutocutError, Cancelled
from ..infrastructure.process_runner import CancelToken
from . import cache, edit_planner, media_prepare, model_manager, render_engine, scene_detection, transcription, vad_service
from .audio_processing import measure

log = logging.getLogger("autocut.jobs")


class Reporter:
    """emit(estado, texto da etapa, fração 0..1 da etapa, fração geral)"""

    def __init__(self, emit=None):
        self._emit = emit or (lambda *a: None)
        self._last = 0.0

    def stage(self, state: JobState, label: str, lo: float, hi: float):
        self._emit(state, label, 0.0, lo)

        def tick(f: float):
            now = time.time()
            if now - self._last > 0.15 or f >= 1:
                self._last = now
                self._emit(state, label, f, lo + (hi - lo) * f)
        return tick


def analyze(m: MediaInfo, st: EditSettings, cancel: CancelToken, rep: Reporter) -> dict:
    """Roda só o que falta. Cada módulo que falhar vira aviso, sem derrubar a edição."""
    notes: list[str] = []
    timing: dict[str, float] = {}

    def timed(name, fn):
        t = time.time()
        r = fn()
        timing[name] = round(time.time() - t, 1)
        return r

    render_engine.check_source(m)
    tick = rep.stage(JobState.PREPARING, "Preparando vídeo e áudio", 0.0, 0.18)
    files = timed("preparo", lambda: media_prepare.prepare(m, cancel, tick))
    an: dict = {"speech": [], "energy": [], "segments": [], "scenes": [], "motion": [], "faces": [], "lufs": -70.0}

    if m.has_audio:
        a = cache.load_stage(m.identity, "audio", "v1")
        if a is None:
            tick = rep.stage(JobState.ANALYZING, "Detectando fala e pausas", 0.18, 0.24)

            def run():
                return {"speech": vad_service.detect_speech(files["a16"], cancel, tick),
                        "energy": vad_service.energy_db(files["a16"]), "lufs": measure(["-i", str(files["a48"])], cancel)[0]}
            try:
                a = timed("fala", run)
                cache.save_stage(m.identity, "audio", "v1", a)
            except Cancelled:
                raise
            except Exception as e:  # noqa: BLE001
                log.exception("vad")
                notes.append("A detecção de fala falhou; as pausas foram estimadas pelo volume.")
                a = {"speech": [], "energy": vad_service.energy_db(files["a16"]), "lufs": -70.0}
                log.error("%r", e)
        an.update(a)
    else:
        notes.append("O vídeo não tem áudio: a edição usou só a análise visual.")

    if an["speech"] and st.model != "nenhum":
        model = model_manager.best_installed(st.model)
        if not model:
            notes.append("Modelo de transcrição não instalado: edição feita sem legendas nem análise do texto.")
        else:
            if model != st.model:
                notes.append(f"Modelo “{st.model}” não instalado; usado “{model}”.")
            key = f"{model}|{st.language}|{st.performance == 'economico'}|3"
            tr = cache.load_stage(m.identity, "transcript", key)
            if tr is None:
                tick = rep.stage(JobState.ANALYZING, "Transcrevendo a fala", 0.24, 0.72)
                try:
                    tr = timed("transcrição", lambda: transcription.transcribe(
                        files["a16"], model_manager.model_path(model), st.language, st.performance, an["speech"], cancel, tick))
                    cache.save_stage(m.identity, "transcript", key, tr)
                except Cancelled:
                    raise
                except AutocutError as e:
                    log.error("%s | %s", e.message, e.detail)
                    notes.append(e.message + " A edição continuou sem legendas.")
                except Exception:  # noqa: BLE001
                    log.exception("transcrição")
                    notes.append("A transcrição falhou; a edição continuou sem legendas.")
            if tr:
                an["segments"], an["language"] = tr["segments"], tr["language"]
                notes += tr.get("notes", [])
    elif m.has_audio and not an["speech"]:
        notes.append("Nenhuma fala encontrada: não há legendas.")

    vis = cache.load_stage(m.identity, "visual", st.performance)
    if vis is None:
        tick = rep.stage(JobState.ANALYZING, "Analisando cenas, movimento e rostos", 0.72, 0.95)
        try:
            vis = timed("visual", lambda: scene_detection.analyze(m, files["proxy"], files["proxy"].with_name("thumbs.jpg"),
                                                                 st.performance, cancel, tick))
            cache.save_stage(m.identity, "visual", st.performance, vis)
        except Cancelled:
            raise
        except Exception:  # noqa: BLE001
            log.exception("visual")
            vis = {}
            notes.append("A análise visual falhou; o enquadramento ficou centralizado.")
    notes += vis.get("notes", [])
    an.update({k: vis[k] for k in ("scenes", "motion", "faces", "thumb_every_ms", "thumb_size", "thumb_count") if k in vis})
    an["notes"], an["timing"] = notes, timing
    return an


def auto_edit(m: MediaInfo, st: EditSettings, cancel: CancelToken, rep: Reporter) -> dict:
    t = time.time()
    an = analyze(m, st, cancel, rep)
    tick = rep.stage(JobState.EDITING, "Montando a edição", 0.95, 1.0)
    plans, plan_notes = edit_planner.make_plans(an, m, st)
    if any(p.audio.denoise for p in plans):
        try:
            media_prepare.denoised_audio(m, cancel)
        except AutocutError as e:
            log.error("%s | %s", e.message, e.detail)
            for p in plans:
                p.audio.denoise = False
            plan_notes.append("A redução de ruído falhou e foi desligada.")
    tick(1.0)
    report = {"notes": list(dict.fromkeys(an["notes"] + plan_notes)), "timing": an["timing"], "seconds": round(time.time() - t, 1),
              "language": an.get("language", ""), "speech_ms": sum(b - a for a, b in an["speech"]),
              "scenes": len(an["scenes"]), "lufs": an["lufs"], "model": st.model,
              "faces": sum(1 for _, f in an["faces"] if f), "face_samples": len(an["faces"])}
    return {"plans": [p.to_dict() for p in plans], "report": report}


def export_many(items: list[dict], m: MediaInfo, cancel: CancelToken, rep: Reporter, encoder: str = "auto") -> list[dict]:
    """items: [{plan, dest, overwrite, srt, ass}]. Exporta em sequência com nomes únicos."""
    out = []
    n = len(items)
    for i, it in enumerate(items):
        plan = EditPlan.from_dict(it["plan"])
        label = f"Exportando {plan.name}" + (f" ({i + 1} de {n})" if n > 1 else "")
        tick = rep.stage(JobState.EXPORTING, label, i / n, (i + 1) / n)
        out.append(render_engine.export(plan, m, Path(it["dest"]), cancel, tick, encoder, it.get("overwrite", False),
                                        it.get("srt", False), it.get("ass", False)))
    return out
