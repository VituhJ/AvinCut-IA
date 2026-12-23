"""Transforma detecções de rosto em um caminho de recorte estável (centro X normalizado)."""
from statistics import median

from ..domain.edit_plan import CropKey

MIN_CONF = 0.35       # fração mínima de amostras com rosto para confiar na cena
DEAD_ZONE = 0.05


def pick(faces: list[list[float]], last: float | None) -> list[float] | None:
    """Regra com vários rostos: o maior; em quase empate, o mais próximo do anterior."""
    if not faces:
        return None
    big = max(f[2] * f[3] for f in faces)
    near = [f for f in faces if f[2] * f[3] >= 0.7 * big]
    return min(near, key=lambda f: abs(f[0] - last)) if last is not None else max(near, key=lambda f: f[2] * f[3])


def crop_path(samples: list, scenes: list[int], a: int, b: int, crop_w: float) -> tuple[list[CropKey], float]:
    """Pontos-chave para [a, b) e a confiança (0..1). crop_w = largura do recorte / largura da fonte."""
    lo, hi = crop_w / 2, 1 - crop_w / 2
    if lo >= hi:
        return [], 1.0
    keys: list[CropKey] = []
    bounds = [a, *[s for s in scenes if a < s < b], b]
    seen = total = 0
    last = None
    for x, y in zip(bounds, bounds[1:]):
        pts = []
        last = None                               # cena nova: não herda o sujeito
        inside = [s for s in samples if x <= s[0] < y]
        for t, faces in inside:
            f = pick(faces, last)
            if f:
                last = f[0]
                pts.append((t, f[0]))
        total += max(1, len(inside))
        if len(pts) < MIN_CONF * max(1, len(inside)):
            # Baixa confiança: mantém o enquadramento anterior ou o centro, sem procurar sujeito.
            keys.append(CropKey(x, keys[-1].cx if keys else 0.5, True))
            continue
        seen += len(pts)
        smooth = [(t, median(p[1] for p in pts[max(0, i - 3):i + 4])) for i, (t, _) in enumerate(pts)]
        cx = [min(hi, max(lo, v)) for _, v in smooth]
        zone = max(DEAD_ZONE, crop_w * 0.18)
        if max(cx) - min(cx) <= zone:
            keys.append(CropKey(x, round(median(cx), 4), True))
            continue
        # Segue o sujeito só quando ele sai da zona morta; velocidade limitada a 35% do quadro/s.
        cur, t0 = cx[0], x
        keys.append(CropKey(x, round(cur, 4), True))
        for (t, _), v in zip(smooth, cx):
            if abs(v - cur) > zone:
                need = round(abs(v - cur) / 0.35 * 1000)
                start = max(t0, t - 150)
                keys.append(CropKey(int(start), round(cur, 4)))
                t0 = start + max(400, need)
                cur = v
                keys.append(CropKey(int(t0), round(cur, 4)))
    keys.sort(key=lambda k: k.t)
    return keys, seen / max(1, total)


def cx_at(path: list[CropKey], t: float) -> float:
    if not path:
        return 0.5
    prev = path[0]
    for k in path:
        if k.t > t:
            if k.cut or k.t == prev.t:
                return prev.cx
            u = (t - prev.t) / (k.t - prev.t)
            u = u * u * (3 - 2 * u)
            return prev.cx + (k.cx - prev.cx) * u
        prev = k
    return prev.cx
