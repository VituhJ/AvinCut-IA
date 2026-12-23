"""Transcrição local com Faster-Whisper, com tempo por palavra."""
import logging
import os
from pathlib import Path

import numpy as np

from ..errors import AutocutError
from ..infrastructure.capabilities import detect, threads
from ..infrastructure.process_runner import CancelToken
from .avstub import install
from .wav import open_pcm16

log = logging.getLogger("autocut.asr")


def _load(model_dir: Path, performance: str, notes: list[str]):
    os.environ["HF_HUB_OFFLINE"] = "1"      # inferência nunca acessa a rede
    install()
    from faster_whisper import WhisperModel
    tries = []
    if detect().get("cuda_devices"):
        tries.append(("cuda", "int8_float16"))
    tries.append(("cpu", "int8"))
    err = None
    for dev, ct in tries:
        try:
            model = WhisperModel(str(model_dir), device=dev, compute_type=ct, cpu_threads=threads(performance),
                                 local_files_only=True)
            if dev == "cuda":                # valida de verdade antes de confiar
                list(model.transcribe(np.zeros(16000, np.float32), language="pt")[0])
            return model, dev
        except Exception as e:               # noqa: BLE001 - qualquer falha de backend leva ao próximo
            err = e
            log.warning("backend %s falhou: %r", dev, e)
            if dev == "cuda":
                notes.append("A GPU NVIDIA não pôde ser usada na transcrição; foi usada a CPU.")
    raise AutocutError("O modelo de transcrição não pôde ser carregado. Reinstale-o em Preferências.", repr(err))


def snap_words(words: list[dict], speech: list[list[int]]) -> list[dict]:
    """Corrige palavras que o modelo esticou para dentro de uma pausa, usando a fala detectada."""
    prev = 0
    for w in words:
        hits = [(min(w["end"], y) - max(w["start"], x), x, y) for x, y in speech if x < w["end"] and y > w["start"]]
        if hits:
            # Atravessou uma pausa: vale a última fala tocada (o modelo adianta inícios, não atrasa fins).
            n, x, y = max((h for h in hits if h[0] >= 40), default=max(hits), key=lambda h: h[1])
            if w["start"] < x - 60:
                w["start"] = x - 30
            if w["end"] > y + 150:
                w["end"] = y + 80
        w["start"] = max(w["start"], prev)
        w["end"] = max(w["end"], w["start"] + 40)
        prev = w["end"]
    # Primeira palavra da frase colada na frase anterior, com a fala dela só depois da pausa.
    for p, w, n in zip(words, words[1:], words[2:]):
        if p["text"][-1] in ".?!…" and w["start"] - p["end"] < 200 and n["start"] - w["end"] > 600:
            on = next((x for x, y in speech if w["end"] < x <= n["start"] + 60), None)
            if on is not None:
                split = on + min(180, max(60, (n["end"] - on) // 3))
                n["start"] = max(n["start"], split)
                w["start"], w["end"] = on, n["start"]
    return words


def transcribe(a16: Path, model_dir: Path, language: str, performance: str, speech: list[list[int]],
               cancel: CancelToken | None = None, progress=None) -> dict:
    notes: list[str] = []
    model, device = _load(model_dir, performance, notes)
    pcm, rate = open_pcm16(a16)
    audio = np.asarray(pcm[:, 0], np.float32) / 32768
    total = max(1.0, len(audio) / rate)
    it, info = model.transcribe(
        audio, language=None if language == "auto" else language, word_timestamps=True, vad_filter=True,
        vad_parameters=dict(min_silence_duration_ms=500, speech_pad_ms=200),
        beam_size=1 if performance == "economico" else 5, condition_on_previous_text=False,
        hallucination_silence_threshold=2.0)
    segs = []
    for s in it:
        if cancel:
            cancel.check()
        if progress:
            progress(min(1.0, s.end / total))
        a, b = round(s.start * 1000), round(s.end * 1000)
        voiced = sum(max(0, min(b, y) - max(a, x)) for x, y in speech)
        if voiced < 0.1 * max(1, b - a) or (s.no_speech_prob > 0.7 and s.avg_logprob < -1.0):
            continue                          # provável alucinação em trecho sem voz
        words = [{"text": w.word.strip(), "start": round(w.start * 1000), "end": round(w.end * 1000),
                  "p": round(float(w.probability), 3)} for w in (s.words or []) if w.word.strip()]
        segs.append({"text": s.text.strip(), "start": a, "end": b, "words": words})
    snap_words([w for s in segs for w in s["words"]], speech)
    for s in segs:
        if s["words"]:
            s["start"], s["end"] = s["words"][0]["start"], s["words"][-1]["end"]
    return {"language": info.language, "language_prob": round(float(info.language_probability), 3),
            "device": device, "segments": segs, "notes": notes}
