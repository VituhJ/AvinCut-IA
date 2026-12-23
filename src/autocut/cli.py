"""CLI e worker. A interface gráfica usa este mesmo programa como processo de trabalho."""
import argparse
import json
import logging
import sys
import threading
from pathlib import Path

from . import APP_NAME, __version__
from .errors import AutocutError, Cancelled
from .infrastructure.logging import setup_logging
from .infrastructure.process_runner import CancelToken, own_process_tree


def _utf8():
    for s in (sys.stdout, sys.stderr):
        if s and hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")


def _worker(args) -> int:
    """Lê um trabalho JSON (arquivo) e escreve eventos JSON por linha. "cancel" no stdin cancela."""
    from .domain.media import MediaInfo
    from .domain.presets import EditSettings
    from .services import job_manager, media_prepare, model_manager
    lock = threading.Lock()

    def send(**kw):
        with lock:
            sys.stdout.write(json.dumps(kw, ensure_ascii=False) + "\n")
            sys.stdout.flush()

    cancel = CancelToken()

    def listen():
        for line in sys.stdin:
            if line.strip() == "cancel":
                break
        cancel.cancel()                      # inclui o stdin fechado: a interface morreu
    threading.Thread(target=listen, daemon=True).start()
    try:
        job = json.loads(Path(args.job).read_text("utf-8"))
        rep = job_manager.Reporter(lambda s, l, f, o: send(event="progress", state=s.value, label=l, stage=round(f, 4),
                                                           total=round(o, 4)))
        kind = job["kind"]
        media = MediaInfo.from_dict(job["media"]) if job.get("media") else None
        if kind == "edit":
            res = job_manager.auto_edit(media, EditSettings.from_dict(job["settings"]), cancel, rep)
        elif kind == "prepare":
            tick = rep.stage(job_manager.JobState.PREPARING, "Preparando a prévia", 0, 1)
            media_prepare.prepare(media, cancel, tick)
            res = {}
        elif kind == "export":
            res = job_manager.export_many(job["items"], media, cancel, rep, job.get("encoder", "auto"))
        elif kind == "model":
            tick = rep.stage(job_manager.JobState.PREPARING, "Baixando modelo de transcrição", 0, 1)
            res = {"path": str(model_manager.download(job["model"], cancel, tick))}
        elif kind == "import_model":
            rep.stage(job_manager.JobState.PREPARING, "Verificando o modelo", 0, 1)
            res = {"model": model_manager.import_folder(Path(job["folder"]), cancel)}
        else:
            raise AutocutError(f"Trabalho desconhecido: {kind}")
        send(event="done", result=res)
        return 0
    except Cancelled:
        send(event="cancelled")
        return 3
    except AutocutError as e:
        logging.getLogger("autocut").error("%s | %s", e.message, e.detail)
        send(event="error", message=e.message, detail=e.detail[-3000:])
        return 1
    except Exception as e:  # noqa: BLE001
        logging.getLogger("autocut").exception("worker")
        if cancel.cancelled:
            send(event="cancelled")
            return 3
        send(event="error", message="Ocorreu um erro inesperado. O registro técnico foi salvo no computador.", detail=repr(e))
        return 1


def _bar(state, label, f, total):
    print(f"\r[{total:6.1%}] {label:<44} {f:6.1%}", end="", file=sys.stderr, flush=True)


def _edit(a) -> int:
    from .domain.edit_plan import EditPlan
    from .domain.presets import EditSettings
    from .domain.project import Project
    from .services import job_manager, project_store
    from .services.media_probe import probe
    from .services.render_engine import safe_name
    m = probe(a.video)
    st = EditSettings.from_dict({k: v for k, v in dict(
        preset=a.preset, intensity=a.intensity, outputs=a.outputs, model=a.model, language=a.language, resolution=a.res,
        quality=a.quality, aspect=a.aspect, shorts_count=a.shorts, shorts_min_ms=a.min * 1000, shorts_max_ms=a.max * 1000,
        target_ms=a.target * 1000, performance=a.perf, music_path=a.music, encoder=a.encoder,
        remove_silence=not a.keep_silence, trim_edges_only=a.trim_edges_only,
        captions=False if a.no_captions else None, zoom=False if a.no_zoom else None,
        transitions=True if a.transitions else None, denoise=True if a.denoise else None).items()})
    cancel, rep = CancelToken(), job_manager.Reporter(_bar)
    r = job_manager.auto_edit(m, st, cancel, rep)
    print(file=sys.stderr)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    stem = safe_name(Path(a.video).stem)
    plans = [EditPlan.from_dict(p) for p in r["plans"]]
    project_store.save(Project(stem, m, st, plans, plans[0].id, r["report"]), out / f"{stem}.autocut")
    print(json.dumps(r["report"], ensure_ascii=False))
    for p in plans:
        print(json.dumps({"plano": p.name, "modo": p.mode, **p.info}, ensure_ascii=False))
    if not a.plan_only:
        res = job_manager.export_many([{"plan": p.to_dict(), "dest": str(out / f"{stem} - {safe_name(p.name)}.mp4"), "srt": a.srt,
                                        "ass": a.ass} for p in plans], m, cancel, rep, a.encoder)
        print(file=sys.stderr)
        for x in res:
            print(json.dumps(x, ensure_ascii=False))
    return 0


def main(argv=None) -> int:
    _utf8()
    ap = argparse.ArgumentParser(prog="avincut-cli", description=f"{APP_NAME} {__version__}: edição automática local")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("probe", help="mostra os dados de um vídeo")
    s.add_argument("video")
    s = sub.add_parser("caps", help="testa codificadores e hardware")
    s = sub.add_parser("models", help="lista, baixa, importa ou remove modelos")
    s.add_argument("action", choices=["list", "download", "import", "remove"])
    s.add_argument("arg", nargs="?")
    s = sub.add_parser("edit", help="edita automaticamente e exporta")
    s.add_argument("video")
    s.add_argument("--out", default="out")
    s.add_argument("--preset", default="padrao", choices=["padrao", "gaming", "podcast", "vlog", "shorts", "cinema"])
    s.add_argument("--outputs", choices=["completo", "shorts", "ambos"])
    s.add_argument("--intensity", default="media", choices=["leve", "media", "alta"])
    s.add_argument("--model", default="small")
    s.add_argument("--language", default="auto")
    s.add_argument("--res", type=int, default=1080, choices=[720, 1080])
    s.add_argument("--aspect", default="16:9", choices=["16:9", "9:16", "1:1"])
    s.add_argument("--quality", default="media", choices=["baixa", "media", "alta"])
    s.add_argument("--shorts", type=int, default=3)
    s.add_argument("--min", type=int, default=15)
    s.add_argument("--max", type=int, default=60)
    s.add_argument("--target", type=int, default=0, help="duração desejada do vídeo completo, em segundos")
    s.add_argument("--perf", default="equilibrado", choices=["economico", "equilibrado", "rapido"])
    s.add_argument("--music", default="")
    s.add_argument("--encoder", default="auto")
    pauses = s.add_mutually_exclusive_group()
    pauses.add_argument("--keep-silence", action="store_true", help="preserva as pausas")
    pauses.add_argument("--trim-edges-only", action="store_true", help="apara apenas as pausas das extremidades")
    for f in ("no-captions", "no-zoom", "transitions", "denoise", "srt", "ass", "plan-only"):
        s.add_argument(f"--{f}", action="store_true")
    s = sub.add_parser("export", help="exporta os planos de um projeto .autocut")
    s.add_argument("project")
    s.add_argument("--out", default="out")
    s.add_argument("--srt", action="store_true")
    s = sub.add_parser("worker")
    s.add_argument("job")
    a = ap.parse_args(argv)
    setup_logging("worker" if a.cmd == "worker" else "cli")
    own_process_tree()
    if a.cmd == "worker":
        return _worker(a)
    try:
        if a.cmd == "probe":
            from .services.media_probe import probe
            print(json.dumps(probe(a.video).to_dict(), ensure_ascii=False, indent=1))
        elif a.cmd == "caps":
            from .infrastructure.capabilities import detect
            print(json.dumps(detect(True), ensure_ascii=False, indent=1))
        elif a.cmd == "models":
            from .services import model_manager as mm
            if a.action == "list":
                for m in mm.manifest():
                    print(f"{m['key']:6} {mm.total_size(m) / 1e6:7.0f} MB  {'instalado' if mm.installed(m['key']) else '-':10} "
                          f"{m['title']} | {m['license']} | {m['source']}")
            elif a.action == "download":
                m = mm.spec(a.arg or "small")
                print(f"Baixando {mm.total_size(m) / 1e6:.0f} MB de {m['source']}", file=sys.stderr)
                print(mm.download(m["key"], None, lambda f: _bar("", "Baixando", f, f)))
            elif a.action == "import":
                print(mm.import_folder(Path(a.arg or ".")))
            else:
                mm.remove(a.arg or "")
        elif a.cmd == "edit":
            return _edit(a)
        elif a.cmd == "export":
            from .services import job_manager, project_store
            from .services.render_engine import safe_name
            pr = project_store.load(Path(a.project))
            for x in job_manager.export_many([{"plan": p.to_dict(), "dest": str(Path(a.out) / f"{safe_name(p.name)}.mp4"), "srt": a.srt}
                                              for p in pr.plans], pr.media, CancelToken(), job_manager.Reporter(_bar)):
                print(json.dumps(x, ensure_ascii=False))
        return 0
    except AutocutError as e:
        logging.getLogger("autocut").error("%s | %s", e.message, e.detail)
        print(f"\nErro: {e.message}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nCancelado.", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
