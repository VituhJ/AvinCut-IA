"""Exportação: compõe os quadros do EditPlan, codifica, valida e só então entrega o arquivo."""
import logging
import os
import queue
import re
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path

from ..domain.edit_plan import SAMPLE_RATE, EditPlan, Timeline
from ..domain.media import MediaInfo
from ..errors import AutocutError
from ..infrastructure import paths
from ..infrastructure.capabilities import CPU_ENCODERS, ENCODERS, choose_encoders, encoder_args, pix_fmt
from ..infrastructure.process_runner import CancelToken, StderrTail, kill, popen, run
from . import caption_builder, media_prepare
from .audio_processing import CEILING, RAW_IN, AudioMixer, master_gain, measure
from .ffmpeg_service import BASE, ffmpeg
from .media_probe import file_identity, probe
from .preview_engine import FrameStream

log = logging.getLogger("autocut.render")
BPP = {"baixa": 0.075, "media": 0.14, "alta": 0.24}


def bitrate(plan: EditPlan) -> int:
    e = plan.export
    fps = e.fps_num / e.fps_den
    eff = min(fps, 30) + max(0, fps - 30) * 0.5
    return max(600_000, round(e.width * e.height * eff * BPP.get(e.quality, 0.14)))


def unique_path(p: Path) -> Path:
    if not p.exists():
        return p
    for i in range(2, 10000):
        c = p.with_name(f"{p.stem} ({i}){p.suffix}")
        if not c.exists():
            return c
    raise AutocutError("Há arquivos demais com esse nome na pasta de destino.")


def safe_name(s: str) -> str:
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "-", s).strip(" .")[:120] or "video"
    return "_" + s if re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)", s) else s


def _discard(p: Path):
    """O Windows (ou o antivírus) pode segurar o arquivo por instantes após o fim do FFmpeg."""
    for _ in range(40):
        try:
            p.unlink(missing_ok=True)
            return
        except OSError:
            time.sleep(0.1)
    log.warning("temporário não removido: %s", p)


def check_source(media: MediaInfo):
    p = Path(media.path)
    if not p.is_file():
        raise AutocutError(f"O vídeo original “{p.name}” não está mais em {p.parent}. "
                           "Devolva o arquivo ao local para continuar.")
    if p.stat().st_size != media.size_bytes or file_identity(p) != media.identity:
        raise AutocutError(f"O vídeo original “{p.name}” foi modificado depois da edição. Importe-o de novo.")


class _Writer(threading.Thread):
    """Alimenta o encoder fora da thread de composição."""

    def __init__(self, pipe):
        super().__init__(daemon=True)
        self.q: queue.Queue = queue.Queue(8)
        self.pipe, self.error = pipe, None
        self.start()

    def run(self):
        while (f := self.q.get()) is not None:
            if self.error is None:
                try:
                    self.pipe.write(memoryview(f).cast("B"))
                except (OSError, ValueError) as e:
                    self.error = e
        try:
            self.pipe.close()
        except OSError:
            pass


def _encode(plan, media, enc, audio: Path | None, gain: float, out: Path, cancel, progress):
    e = plan.export
    tl = Timeline(plan)
    fps = f"{e.fps_num}/{e.fps_den}"
    cmd = [ffmpeg(), "-hide_banner", "-loglevel", "error", "-nostats", "-progress", "pipe:1", "-y",
           "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{e.width}x{e.height}", "-r", fps, "-i", "pipe:0"]
    if audio:
        cmd += [*RAW_IN, "-i", str(audio)]
    cmd += ["-map", "0:v", "-vf", f"scale=out_color_matrix=bt709:out_range=tv,format={pix_fmt(enc)},"
            "setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709:range=tv",
            *encoder_args(enc, bitrate(plan), round(2 * e.fps_num / e.fps_den))]
    if audio:
        cmd += ["-map", "1:a", "-af", f"volume={gain:.2f}dB,alimiter=limit={CEILING}:level=false:attack=3:release=60:latency=true",
                "-c:a", "aac", "-b:a", "192k", "-ar", str(SAMPLE_RATE)]
    cmd += ["-movflags", "+faststart", "-f", "mp4", str(out)]
    p = popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=1 << 20)
    cancel.attach(p)
    err = StderrTail(p.stderr)

    def watch():
        for raw in iter(p.stdout.readline, b""):
            m = re.match(rb"frame=\s*(\d+)", raw)
            if m and progress:
                progress(min(1.0, int(m.group(1)) / max(1, tl.frames)))
        p.stdout.close()
    w = threading.Thread(target=watch, daemon=True)
    w.start()
    writer = _Writer(p.stdin)
    stream = None
    try:
        stream = FrameStream(plan, media, cancel=cancel)
        while (f := stream.next()) is not None:
            cancel.check()
            if writer.error:
                break
            writer.q.put(f)
        writer.q.put(None)
        writer.join()
        code = p.wait()
        w.join(5)
        cancel.check()
        if code != 0 or writer.error:
            raise AutocutError(f"O codificador {ENCODERS[enc]} falhou.", err.text() or repr(writer.error))
    except BaseException:
        kill(p)
        while not writer.q.empty():
            writer.q.get_nowait()
        writer.q.put(None)
        writer.join(5)
        p.wait()
        raise
    finally:
        if stream:
            stream.close()
        cancel.detach(p)


def validate(out: Path, plan: EditPlan, has_audio: bool, cancel: CancelToken | None = None) -> dict:
    """FFprobe + decodificação real. Levanta erro se o arquivo não corresponder ao plano."""
    e, tl = plan.export, Timeline(plan)
    m = probe(out)
    expect = tl.duration
    problems = []
    if (m.width, m.height) != (e.width, e.height):
        problems.append(f"resolução {m.width}x{m.height}")
    if abs(m.duration_ms - expect) > max(120, 3000 * e.fps_den / e.fps_num):
        problems.append(f"duração {m.duration_ms} ms, esperado {expect} ms")
    if m.has_audio != has_audio:
        problems.append("faixa de áudio")
    parts = [[]] if expect < 600_000 else [["-t", "20"], ["-ss", f"{expect / 1000 - 20:.2f}"]]
    for part in parts:
        code, _, err = run([ffmpeg(), *BASE, "-xerror", *part, "-i", str(out), "-f", "null", "-"], cancel)
        if code != 0 or err.strip():
            problems.append("decodificação: " + err[:300])
    if problems:
        raise AutocutError("O vídeo exportado não passou na verificação e foi descartado.", "; ".join(problems))
    return {"path": str(out), "size_bytes": out.stat().st_size, "duration_ms": m.duration_ms, "width": m.width,
            "height": m.height, "fps": round(e.fps_num / e.fps_den, 3), "video_codec": m.video_codec,
            "audio_codec": m.audio_codec}


def export(plan: EditPlan, media: MediaInfo, dest: Path, cancel: CancelToken | None = None, progress=None,
           encoder: str = "auto", overwrite: bool = False, srt: bool = False, ass: bool = False) -> dict:
    cancel = cancel or CancelToken()
    dest = Path(dest)
    t0 = time.time()
    plan.validate()
    if not plan.segments:
        raise AutocutError("Não há nada na timeline para exportar.")
    check_source(media)
    if dest.exists() and dest.resolve() == Path(media.path).resolve():
        raise AutocutError("Escolha outro nome: a exportação não pode substituir o vídeo original.")
    media_prepare.prepare(media, cancel)
    tl = Timeline(plan)
    dest.parent.mkdir(parents=True, exist_ok=True)
    need = bitrate(plan) / 8 * tl.duration / 1000 * 1.4 + 50e6
    if shutil.disk_usage(dest.parent).free < need:
        raise AutocutError(f"Espaço insuficiente na pasta de destino (cerca de {need / 1e6:.0f} MB necessários).")
    notes: list[str] = []
    uid = uuid.uuid4().hex[:8]
    raw = paths.tmp_dir() / f"mix_{uid}.f32"
    part = dest.parent / f".autocut-{uid}.part"
    try:
        gain, lufs, audio = 0.0, None, None
        mixer = AudioMixer(plan, media, cancel)
        if not mixer.silent:
            mixer.write_raw(raw, cancel)
            audio = raw
            lufs, _ = measure([*RAW_IN, "-i", str(raw)], cancel)
            gain = master_gain(plan, lufs)
        encs = choose_encoders(encoder)
        if encoder != "auto" and encoder not in encs:
            notes.append(f"{ENCODERS.get(encoder, encoder)} não funciona neste computador; usada a CPU.")
        last: AutocutError | None = None
        for enc in encs:
            try:
                _encode(plan, media, enc, audio, gain, part, cancel, progress)
                info = validate(part, plan, audio is not None, cancel)
                break
            except AutocutError as e:
                last = e
                log.error("%s: %s | %s", enc, e.message, e.detail)
                if "original" in e.message:         # erro de leitura: trocar de encoder não ajuda
                    raise
                notes.append(f"{ENCODERS[enc]} falhou; tentando outra opção.")
        else:
            raise last or AutocutError("Nenhum codificador H.264 funcionou neste computador.")
        cancel.check()
        if overwrite:
            os.replace(part, dest)
        else:
            while True:                             # os.rename falha se já existir: nunca sobrescreve
                dest = unique_path(dest)
                try:
                    os.rename(part, dest)
                    break
                except FileExistsError:
                    continue
        info.update(path=str(dest), encoder=enc, encoder_name=ENCODERS[enc], cpu=enc in CPU_ENCODERS, notes=notes,
                    lufs_in=lufs, gain_db=round(gain, 2), seconds=round(time.time() - t0, 1))
        if srt:
            s = unique_path(dest.with_suffix(".srt")) if not overwrite else dest.with_suffix(".srt")
            s.write_text(caption_builder.to_srt(plan), "utf-8-sig")
            info["srt"] = str(s)
        if ass:
            s = unique_path(dest.with_suffix(".ass")) if not overwrite else dest.with_suffix(".ass")
            s.write_text(caption_builder.to_ass(plan), "utf-8-sig")
            info["ass"] = str(s)
        return info
    except OSError as e:
        raise AutocutError("Não foi possível gravar na pasta de destino. Verifique a permissão e o espaço.", repr(e)) from e
    finally:
        raw.unlink(missing_ok=True)
        _discard(part)


