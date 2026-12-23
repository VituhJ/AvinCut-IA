"""Gera mídias de teste 100% sintéticas (sem conteúdo pessoal ou de terceiros).

Fala: voz "Maria" pt-BR do próprio Windows (SAPI), texto escrito para este projeto.
Imagem: formas desenhadas com OpenCV. Uso interno de teste; nada disto é distribuído.
"""
import json
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from autocut.services.ffmpeg_service import ffmpeg  # noqa: E402

FRASES = [
    ("Você sabia que o maior erro de quem grava vídeos é esquecer do áudio?", 1.0),
    ("Hoje eu vou mostrar três dicas simples para melhorar a sua gravação.", 2.6),
    ("A primeira dica é gravar em um lugar silencioso, longe da rua.", 0.35),
    ("Feche as janelas, desligue o ventilador e use um microfone próximo da boca.", 3.4),
    ("A segunda dica é cuidar da iluminação do ambiente.", 0.4),
    ("Uma luz suave na frente do rosto deixa a imagem muito mais bonita.", 2.2),
    ("E a terceira dica é cortar as pausas longas durante a edição.", 0.5),
    ("O público presta mais atenção quando o ritmo é bom.", 4.0),
    ("Quer saber qual é o segredo de um bom começo?", 0.4),
    ("Faça uma pergunta interessante nos primeiros segundos do vídeo.", 1.8),
    ("Depois explique o assunto com calma e termine com uma conclusão clara.", 2.8),
    ("Se essas dicas ajudaram, conte nos comentários como foi a sua experiência.", 1.5),
]
SR = 48000


def tts(texts, folder):
    ps = ["Add-Type -AssemblyName System.Speech", "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer",
          "$s.SelectVoice('Microsoft Maria Desktop')",
          "$f=New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(48000,[System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,[System.Speech.AudioFormat.AudioChannel]::Mono)"]
    for i, t in enumerate(texts):
        ps += [f"$s.SetOutputToWaveFile('{folder}\\{i}.wav',$f)", f"$s.Speak('{t}')"]
    ps.append("$s.Dispose()")
    f = Path(folder) / "t.ps1"
    f.write_text("\n".join(ps), "utf-8-sig")
    subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(f)], check=True)
    out = []
    for i in range(len(texts)):
        with wave.open(str(Path(folder) / f"{i}.wav")) as w:
            x = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
        nz = np.nonzero(np.abs(x) > 0.01)[0]
        out.append(x[nz[0]:nz[-1]])
    return out


def face(img, cx, cy, r, blink=False):
    """Rosto desenhado, suficiente para o detector."""
    sk, sh, hair = (150, 185, 228), (120, 155, 205), (30, 40, 60)
    cv2.ellipse(img, (cx, cy + int(r * 2.3)), (int(r * 1.7), int(r * 1.2)), 0, 180, 360, (110, 70, 40), -1)
    cv2.rectangle(img, (cx - r // 3, cy + r // 2), (cx + r // 3, cy + int(r * 1.4)), sh, -1)
    cv2.ellipse(img, (cx, cy - int(r * .15)), (int(r * .92), int(r * 1.15)), 0, 0, 360, hair, -1)
    cv2.ellipse(img, (cx, cy), (int(r * .78), r), 0, 0, 360, sk, -1)
    cv2.ellipse(img, (cx, cy - int(r * .95)), (int(r * .8), int(r * .35)), 0, 0, 360, hair, -1)
    for s in (-1, 1):
        ex, ey = cx + s * int(r * .32), cy - int(r * .12)
        cv2.ellipse(img, (ex, ey), (int(r * .16), max(1, int(r * (.02 if blink else .08)))), 0, 0, 360, (245, 245, 245), -1)
        cv2.circle(img, (ex, ey), int(r * .07), (40, 30, 20), -1)
        cv2.ellipse(img, (ex, ey - int(r * .2)), (int(r * .2), int(r * .06)), 0, 180, 360, hair, max(2, r // 18))
    cv2.ellipse(img, (cx, cy + int(r * .2)), (int(r * .11), int(r * .08)), 0, 0, 180, sh, max(2, r // 20))
    cv2.line(img, (cx + int(r * .03), cy - int(r * .05)), (cx + int(r * .09), cy + int(r * .2)), sh, max(2, r // 25))
    cv2.ellipse(img, (cx, cy + int(r * .5)), (int(r * .26), int(r * .1)), 0, 0, 360, (90, 80, 190), -1)
    cv2.line(img, (cx - int(r * .24), cy + int(r * .5)), (cx + int(r * .24), cy + int(r * .5)), (60, 50, 130), max(1, r // 30))
    return cv2.GaussianBlur(img, (0, 0), max(1, r / 60))


def background(w, h, k):
    pal = [((70, 60, 50), (130, 110, 90)), ((40, 80, 60), (90, 150, 120)), ((90, 50, 80), (160, 110, 150)), ((30, 60, 110), (80, 130, 190))]
    a, b = pal[k % 4]
    g = np.linspace(0, 1, h)[:, None, None]
    img = (np.array(a) * (1 - g) + np.array(b) * g).repeat(w, 1).astype(np.uint8)
    rng = np.random.default_rng(k)
    for _ in range(9):
        x, y, s = rng.integers(0, w), rng.integers(0, h), rng.integers(h // 14, h // 5)
        c = tuple(int(v) for v in rng.integers(40, 200, 3))
        cv2.rectangle(img, (int(x), int(y)), (int(x + s), int(y + s)), c, -1)
    return img


class Enc:
    def __init__(self, path, w, h, fps, audio=None, extra=()):
        self.tmp = None
        cmd = [ffmpeg(), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{w}x{h}", "-r", str(fps), "-i", "-"]
        if audio is not None:
            self.tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".raw")
            self.tmp.write(audio.astype(np.float32).tobytes())
            self.tmp.close()
            cmd += ["-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", self.tmp.name, "-c:a", "aac", "-b:a", "160k"]
        cmd += ["-c:v", "h264_mf", "-b:v", "6M", "-g", "60", "-pix_fmt", "nv12", *extra, str(path)]
        self.p = subprocess.Popen(cmd, stdin=subprocess.PIPE)

    def __call__(self, f):
        self.p.stdin.write(f.tobytes())

    def close(self):
        self.p.stdin.close()
        assert self.p.wait() == 0
        if self.tmp:
            Path(self.tmp.name).unlink()


def talk(dest, reps=1, w=1920, h=1080):
    """Fala pt-BR com pausas conhecidas, 4 cenários e um rosto que troca de lado."""
    with tempfile.TemporaryDirectory() as d:
        parts = tts([t for t, _ in FRASES], d)
    a, truth, t = [np.zeros(int(SR * 1.2))], [], 1.2
    for _ in range(reps):
        for x, (txt, gap) in zip(parts, FRASES):
            truth.append({"text": txt, "start": round(t * 1000), "end": round((t + len(x) / SR) * 1000)})
            a += [x * 0.5, np.zeros(int(SR * gap))]
            t += len(x) / SR + gap
    a = np.concatenate(a)
    a = a + np.random.default_rng(1).normal(0, 0.0006, a.size)
    n = int(a.size / SR * 30)
    e = Enc(dest, w, h, 30, a)
    cuts = [truth[i]["start"] - 200 for i in range(2, len(truth), 2)]
    bgs = [background(w, h, k) for k in range(4)]
    k0, base = -1, None
    for i in range(n):
        ms = i * 1000 / 30
        k = sum(ms >= c for c in cuts)
        side = w * (0.30 if k % 2 == 0 else 0.68)
        speaking = any(s["start"] <= ms <= s["end"] for s in truth)
        cx, cy = int(side + 14 * np.sin(i / 23)), int(h * .42 + (6 * np.sin(i / 3) if speaking else 0))
        if k != k0:
            k0, base = k, bgs[k % 4]
        r = h // 6
        img = base.copy()
        y0, y1, x0, x1 = max(0, cy - 2 * r), min(h, cy + 4 * r), max(0, cx - 2 * r), min(w, cx + 2 * r)
        img[y0:y1, x0:x1] = face(img[y0:y1, x0:x1].copy(), cx - x0, cy - y0, r, i % 97 < 4)
        e(img)
    e.close()
    Path(dest).with_suffix(".json").write_text(json.dumps({"frases": truth, "cenas": cuts}, ensure_ascii=False), "utf-8")


def sync(dest, seconds=24, fps=30, size=(640, 360)):
    """Flash branco e bipe no mesmo instante a cada 2 s; cor de fundo muda a cada 6 s."""
    n = seconds * fps
    t = np.arange(seconds * SR) / SR
    a = np.zeros(seconds * SR)
    for s in range(1, seconds, 2):
        m = (t >= s) & (t < s + 0.1)
        a[m] = 0.5 * np.sin(2 * np.pi * 1000 * t[m])
    e = Enc(dest, *size, fps, a)
    for i in range(n):
        s = i / fps
        f = np.full((size[1], size[0], 3), [(60, 30, 30), (30, 60, 30), (30, 30, 60), (50, 50, 20)][int(s // 6) % 4], np.uint8)
        if int(s) % 2 == 1 and s % 1 < 0.1:
            f[:] = 255
        e(f)
    e.close()


def game(dest, seconds=40):
    """Sem fala: movimento e explosões sonoras em 10-20 s, e tela parada e muda em 24-34 s."""
    fps, w, h = 60, 1280, 720
    t = np.arange(seconds * SR) / SR
    rng = np.random.default_rng(3)
    a = rng.normal(0, 0.004, t.size)
    a[(t >= 24) & (t < 34)] = 0
    for s in (10.5, 12, 14.2, 16, 18.3):
        m = (t >= s) & (t < s + 0.5)
        a[m] += rng.normal(0, 0.25, m.sum()) * np.exp(-(t[m] - s) * 6)
    e = Enc(dest, w, h, fps, a)
    bg = background(w, h, 1)
    for i in range(seconds * fps):
        s = i / fps
        x = 0 if 24 <= s < 34 else int(i * (14 if 10 <= s < 20 else 3))
        e(np.roll(bg, x % w, 1))
    e.close()


def ff(*a):
    subprocess.run([ffmpeg(), "-v", "error", "-y", *map(str, a)], check=True)


def main(out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    talk(out / "fala_pt.mp4")
    sync(out / "sync.mp4")
    game(out / "jogo.mp4")
    s = out / "sync.mp4"
    ff("-i", s, "-c", "copy", "-an", out / "sem_audio.mp4")
    ff("-display_rotation", "90", "-i", s, "-c", "copy", out / "rotacionado.mp4")
    ff("-i", s, "-vf", "select='not(between(mod(n,30),4,20))'", "-fps_mode", "vfr", "-c:v", "h264_mf", "-b:v", "2M", "-c:a", "copy", out / "vfr.mp4")
    ff("-i", s, "-c:v", "libvpx-vp9", "-b:v", "1M", "-deadline", "realtime", "-c:a", "libopus", "-t", "8", out / "clipe.webm")
    ff("-i", s, "-vf", "format=yuv420p10le,setparams=color_primaries=bt2020:color_trc=arib-std-b67:colorspace=bt2020nc",
       "-c:v", "libsvtav1", "-preset", "10", "-c:a", "aac", "-t", "6", out / "hdr.mkv")
    ff("-f", "lavfi", "-i", "sine=220:d=10", "-af", "volume=0.5", "-c:a", "pcm_s16le", out / "trilha.wav")
    (out / "invalido.mp4").write_bytes(b"isto nao e um video" * 200)
    (out / "vazio.mp4").write_bytes(b"")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "tests/fixtures/media")
