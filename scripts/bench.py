"""Mede tempo e memória (pico de todos os processos) de uma edição completa."""
import ctypes
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from autocut.domain.presets import EditSettings  # noqa: E402
from autocut.infrastructure import process_runner as pr  # noqa: E402
from autocut.services import job_manager as jm  # noqa: E402
from autocut.services.media_probe import probe  # noqa: E402


def peak_mb() -> int:
    buf = (ctypes.c_byte * 144)()
    k = ctypes.WinDLL("kernel32")
    k.QueryInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p]
    k.QueryInformationJobObject(pr._job_handle, 9, buf, 144, None)
    return int.from_bytes(bytes(buf)[136:144], "little") // 2**20


if __name__ == "__main__":
    pr.own_process_tree()
    m = probe(sys.argv[1])
    st = EditSettings(preset="podcast", outputs="completo", performance=sys.argv[3] if len(sys.argv) > 3 else "equilibrado")
    t = time.time()
    r = jm.auto_edit(m, st, pr.CancelToken(), jm.Reporter())
    a, pa = time.time() - t, peak_mb()
    t = time.time()
    o = jm.export_many([{"plan": r["plans"][0], "dest": str(Path(sys.argv[2]) / "bench.mp4")}], m, pr.CancelToken(), jm.Reporter())
    print(json.dumps({"video_s": m.duration_ms / 1000, "etapas_s": r["report"]["timing"], "analise_s": round(a, 1), "pico_analise_mb": pa,
                      "export_s": round(time.time() - t, 1), "saida_s": o[0]["duration_ms"] / 1000, "pico_total_mb": peak_mb()}))
