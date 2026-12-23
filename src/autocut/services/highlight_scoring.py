"""Seleção explicável de trechos para Shorts. São heurísticas, não previsão de sucesso."""
import re
import unicodedata

import numpy as np

HOOK = re.compile(r"\b(como|por ?que|segredo|erro|nunca|ninguem|voce sabia|imagina|olha|presta atencao|"
                  r"o problema|a verdade|descobri|o melhor|o pior|incrivel|cuidado|dica|primeir[oa]|"
                  r"aconteceu|vou te|vou mostrar|importante|de repente)\b")
WEAK_START = {"e", "mas", "entao", "ai", "porque", "que", "tipo", "ne", "ou", "tambem", "so", "dai", "pois", "isso"}


def norm(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s.lower()) if unicodedata.category(c) != "Mn")


def sentences(segments: list[dict]) -> list[dict]:
    """Frases por pontuação ou pausa longa."""
    out, cur = [], []

    def flush(done: bool):
        if cur:
            out.append({"text": " ".join(w["text"] for w in cur), "start": cur[0]["start"], "end": cur[-1]["end"],
                        "complete": done, "words": len(cur)})
            cur.clear()
    for s in segments:
        ws = s["words"] or [{"text": s["text"], "start": s["start"], "end": s["end"]}]
        for w in ws:
            if cur and w["start"] - cur[-1]["end"] > 900:
                flush(True)
            cur.append(w)
            if w["text"][-1:] in ".?!…":
                flush(True)
            elif len(cur) >= 40:
                flush(False)
    flush(True)
    return out


def _z(v: list[float]) -> np.ndarray:
    a = np.asarray(v, float)
    if a.size == 0:
        return a
    lo, hi = np.percentile(a, 20), np.percentile(a, 95)
    return np.clip((a - lo) / max(hi - lo, 1e-6), 0, 1) if hi - lo > 0.3 else np.zeros_like(a)


class Signals:
    def __init__(self, an: dict):
        self.energy = _z(an.get("energy", []))        # 50 ms
        self.motion = _z(an.get("motion", []))        # 100 ms
        self.scenes = an.get("scenes", [])
        self.speech = an.get("speech", [])

    def mean(self, arr, hop, a, b) -> float:
        x = arr[a // hop:max(a // hop + 1, b // hop)]
        return float(x.mean()) if x.size else 0.0


def score(sig: Signals, a: int, b: int, inside: list[dict], weights: dict) -> tuple[float, list[str], dict]:
    text = norm(" ".join(s["text"] for s in inside))
    words = re.findall(r"\w+", text)
    first = norm(inside[0]["text"]) if inside else ""
    fw = re.findall(r"\w+", first)
    dur = max(1, b - a)
    voiced = sum(max(0, min(b, y) - max(a, x)) for x, y in sig.speech)
    c = {}
    hook = 0.0
    if first:
        hook = 0.55 * bool(HOOK.search(" ".join(fw[:12]))) + 0.35 * ("?" in inside[0]["text"]) + \
            0.2 * bool(re.search(r"\d", first)) + 0.15 * (3 <= len(fw) <= 14)
    c["gancho"] = min(1.0, hook)
    c["fala"] = min(1.0, voiced / dur / 0.85)
    c["energia"] = sig.mean(sig.energy, 50, a, b)
    c["movimento"] = sig.mean(sig.motion, 100, a, b)
    c["cenas"] = min(1.0, sum(a <= s < b for s in sig.scenes) / (dur / 6000))
    c["final"] = float(inside[-1]["complete"]) if inside else 0.4
    c["inicio"] = (0.25 if fw and fw[0] in WEAK_START else 1.0) if inside else 0.5
    used = {k: weights.get(k, 0) for k in c}
    if not inside:
        for k in ("gancho", "fala", "final", "inicio"):
            used[k] = 0
    tot = sum(used.values()) or 1
    val = sum(c[k] * used[k] for k in c) / tot
    rep = len(set(words)) / len(words) if len(words) >= 20 else 1.0
    penalty = 0.0
    if rep < 0.45:
        penalty = (0.45 - rep) * 1.2
    val = max(0.0, val - penalty)
    label = {"gancho": "abertura com gancho", "fala": "fala contínua", "energia": "áudio intenso",
             "movimento": "bastante movimento", "cenas": "variação de cenas", "final": "termina em fim de frase",
             "inicio": "começo claro"}
    top = sorted((k for k in c if used[k] and c[k] >= 0.45), key=lambda k: -c[k] * used[k])[:3]
    why = [label[k] for k in top] or ["melhor trecho disponível entre os candidatos"]
    if penalty:
        why.append("penalizado por repetição")
    if c["inicio"] < 0.5 and used["inicio"]:
        why.append("começa no meio de uma ideia")
    return round(val * 100, 1), why, {k: round(v, 2) for k, v in c.items()}


def _similar(a: str, b: str) -> bool:
    x, y = set(re.findall(r"\w{4,}", norm(a))), set(re.findall(r"\w{4,}", norm(b)))
    return bool(x and y) and len(x & y) / min(len(x), len(y)) > 0.7


def candidates(an: dict, duration_ms: int, weights: dict, min_ms: int, max_ms: int, count: int,
               kept_ms=lambda a, b: b - a) -> list[dict]:
    """`kept_ms(a, b)` diz quanto do trecho sobra depois de remover pausas."""
    sig = Signals(an)
    sents = sentences(an.get("segments", []))
    pool: list[dict] = []

    def add(a, b, inside):
        a, b = max(0, int(a)), min(duration_ms, int(b))
        if b - a < 500:
            return
        sc, why, parts = score(sig, a, b, inside, weights)
        target = min_ms + (max_ms - min_ms) * 0.4
        sc = round(sc * (1 - 0.12 * min(1, abs(kept_ms(a, b) - target) / target)), 1)
        text = " ".join(s["text"] for s in inside)
        pool.append({"start": a, "end": b, "score": sc, "reasons": why, "parts": parts, "text": text[:220],
                     "title": (inside[0]["text"] if inside else "")[:60]})

    for i, s in enumerate(sents):
        for j in range(i, len(sents)):
            k = kept_ms(s["start"], sents[j]["end"])
            if k > max_ms:
                break
            if k >= min_ms:
                before = sents[i - 1]["end"] if i else 0
                after = sents[j + 1]["start"] if j + 1 < len(sents) else duration_ms
                add(max(before, s["start"] - 200), min(after, sents[j]["end"] + 300), sents[i:j + 1])
    # Trechos sem fala (gameplay, paisagem): janelas em volta dos picos de atividade.
    voiced = sum(b - a for a, b in sig.speech)
    if not pool or voiced < 0.35 * duration_ms:
        win = min(duration_ms, int(min(max_ms, max(min_ms, 20000))))
        step = max(1000, win // 4)
        for a in range(0, max(1, duration_ms - win + 1), step):
            near = [c for c in sig.scenes if abs(c - a) < step // 2]
            x = near[0] if near and near[0] + win <= duration_ms else a
            if kept_ms(x, x + win) < 0.6 * min(min_ms, win):
                continue                          # quase tudo seria removido como pausa
            inside = [s for s in sents if s["start"] >= x and s["end"] <= x + win]
            add(x, x + win, inside)
    if not pool:
        end = duration_ms
        while end > 2000 and kept_ms(0, end) > max_ms:
            end -= 1000
        add(0, end, [s for s in sents if s["end"] <= end])
    pool.sort(key=lambda c: -c["score"])
    out: list[dict] = []
    for c in pool:
        if len(out) >= count:
            break
        clash = any(min(c["end"], o["end"]) - max(c["start"], o["start"]) > 0.15 * min(c["end"] - c["start"], o["end"] - o["start"])
                    or c["text"] and _similar(c["text"], o["text"]) for o in out)
        if not clash:
            out.append(c)
    return out
