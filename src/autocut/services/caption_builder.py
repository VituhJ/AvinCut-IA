"""Agrupa palavras transcritas em legendas legíveis e escreve SRT/ASS."""
import math

from ..domain.edit_plan import Caption, CaptionStyle, EditPlan, Timeline, Word

STYLES: dict[str, dict] = {
    # chars por legenda, palavras máx., duração máx., visual padrão
    "minimalista": dict(chars=74, words=14, ms=5000,
                        style=dict(font="Segoe UI Semibold", size=4.6, color="#FFFFFF", highlight="#FFFFFF",
                                   outline="#000000", outline_width=0.07, y=0.88)),
    "destaque": dict(chars=26, words=4, ms=2200,
                     style=dict(font="Arial Black", size=6.4, color="#FFFFFF", highlight="#FFC83D",
                                outline="#000000", outline_width=0.14, y=0.72)),
    "gaming": dict(chars=24, words=4, ms=2000,
                   style=dict(font="Impact", size=7.4, color="#FFFFFF", highlight="#6BF178",
                              outline="#0B0F14", outline_width=0.16, y=0.74)),
    "podcast": dict(chars=64, words=12, ms=5000,
                    style=dict(font="Segoe UI Semibold", size=4.6, color="#F4F1EA", highlight="#F2A65A",
                               outline="#101216", outline_width=0.0, y=0.86)),
}


def style_for(preset: str, vertical: bool) -> CaptionStyle:
    st = CaptionStyle(preset=preset, **STYLES[preset]["style"])
    if vertical:
        st.y = min(st.y, 0.74)      # acima da área coberta pelos botões dos apps verticais
    return st


def _balance(ws: list[dict], chars: int, max_words: int, max_ms: int) -> list[list[dict]]:
    """Divide em partes de tamanho parecido, preferindo quebrar depois de vírgula."""
    size = sum(len(w["text"]) + 1 for w in ws)
    n = max(math.ceil(size / chars), math.ceil(len(ws) / max_words), math.ceil((ws[-1]["end"] - ws[0]["start"]) / max_ms))
    n = min(n, len(ws))
    parts: list[list[dict]] = []
    rest = ws
    while n > 1 and len(rest) > 1:
        goal = sum(len(w["text"]) + 1 for w in rest) / n
        best, acc, pos = None, 0, 1
        for k, w in enumerate(rest[:-1], 1):
            acc += len(w["text"]) + 1
            if k > max_words or (acc > chars and k > 1):
                break
            cost = abs(acc - goal) - (goal * 0.25 if w["text"][-1] in ",;:" else 0)
            if best is None or cost < best:
                best, pos = cost, k
        parts.append(rest[:pos])
        rest = rest[pos:]
        n = max(n - 1, math.ceil(sum(len(w["text"]) + 1 for w in rest) / chars), math.ceil(len(rest) / max_words))
    return [*parts, rest]


def build(segments: list[dict], preset: str, vertical: bool) -> list[Caption]:
    cfg = STYLES[preset]
    chars = round(cfg["chars"] * (0.7 if vertical and cfg["chars"] > 40 else 1))
    out: list[Caption] = []
    for s in segments:
        ws = [w for w in s["words"] if w["text"]]
        if not ws:                   # sem tempo por palavra: uma legenda só, sem inventar precisão
            if s["text"]:
                out.append(Caption(s["text"], s["start"], s["end"]))
            continue
        # 1) blocos naturais: fim de frase ou pausa; 2) blocos longos divididos em partes equilibradas.
        block: list[dict] = []
        for i, w in enumerate(ws):
            block.append(w)
            last = i + 1 == len(ws)
            if last or w["text"][-1] in ".?!…" or ws[i + 1]["start"] - w["end"] > 600:
                for part in _balance(block, chars, cfg["words"], cfg["ms"]):
                    words = [Word(x["text"], int(x["start"]), int(max(x["end"], x["start"] + 40))) for x in part]
                    out.append(Caption(" ".join(x.text for x in words), words[0].start, words[-1].end, words))
                block = []
    # Segura a legenda até a próxima quando o intervalo é curto: evita piscar.
    for a, b in zip(out, out[1:]):
        gap = b.start - a.end
        a.end = b.start if 0 < gap < 300 else min(a.end, b.start) if gap < 0 else a.end + 150
    return [c for c in out if c.end - c.start >= 80]


def _ts(ms: int, sep: str = ",") -> str:
    h, r = divmod(max(0, ms), 3600000)
    m, r = divmod(r, 60000)
    s, x = divmod(r, 1000)
    return f"{h:02}:{m:02}:{s:02}{sep}{x:03}"


def to_srt(plan: EditPlan) -> str:
    return "\n".join(f"{i}\n{_ts(c.start)} --> {_ts(c.end)}\n{c.text}\n"
                     for i, c in enumerate(Timeline(plan).captions(), 1))


def _ass_color(hex_: str) -> str:
    return f"&H00{hex_[5:7]}{hex_[3:5]}{hex_[1:3]}".upper()


def to_ass(plan: EditPlan) -> str:
    e, st = plan.export, plan.caption_style
    from .compositor import font_px
    size = round(font_px(e.width, e.height, st.size) * 1.33)

    def t(ms):
        cs = round(ms / 10)
        return f"{cs // 360000}:{cs // 6000 % 60:02}:{cs // 100 % 60:02}.{cs % 100:02}"
    head = (f"[Script Info]\nScriptType: v4.00+\nPlayResX: {e.width}\nPlayResY: {e.height}\nWrapStyle: 0\n"
            "ScaledBorderAndShadow: yes\n\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, "
            "SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, "
            "Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
            f"Style: Default,{st.font},{size},{_ass_color(st.highlight)},{_ass_color(st.color)},"
            f"{_ass_color(st.outline)},&H80000000,0,0,0,0,100,100,0,0,1,{max(1, round(size * st.outline_width / 2))},0,2,"
            f"{round(e.width * .08)},{round(e.width * .08)},{round(e.height * (1 - st.y) - size / 2)},1\n\n"
            "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")

    def esc(s):
        return s.replace("\\", "\\\u2060").replace("{", "(").replace("}", ")").replace("\n", "\\N")
    rows = []
    for c in Timeline(plan).captions():
        if c.words:
            txt, pos = "", c.start
            for w in c.words:
                if w.start > pos:
                    txt += f"{{\\k{round((w.start - pos) / 10)}}}"
                txt += f"{{\\k{max(1, round((w.end - max(pos, w.start)) / 10))}}}{esc(w.text)} "
                pos = max(pos, w.end)
        else:
            txt = esc(c.text)
        rows.append(f"Dialogue: 0,{t(c.start)},{t(c.end)},Default,,0,0,0,,{txt.strip()}")
    return head + "\n".join(rows) + "\n"
