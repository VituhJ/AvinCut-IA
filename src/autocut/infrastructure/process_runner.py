"""Execução segura de processos: sem shell, sem janela, canceláveis e sem órfãos."""
import ctypes
import logging
import subprocess
import sys
import threading
from collections import deque
from typing import Callable, Sequence

from ..errors import AutocutError, Cancelled

log = logging.getLogger("autocut.proc")
NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
_job_handle = None


class CancelToken:
    def __init__(self):
        self._event = threading.Event()
        self._procs: set[subprocess.Popen] = set()
        self._lock = threading.Lock()

    def cancel(self):
        self._event.set()
        with self._lock:
            for p in list(self._procs):
                kill(p)

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def check(self):
        if self._event.is_set():
            raise Cancelled()

    def attach(self, p: subprocess.Popen):
        with self._lock:
            self._procs.add(p)
        if self._event.is_set():
            kill(p)

    def detach(self, p: subprocess.Popen):
        with self._lock:
            self._procs.discard(p)


def kill(p: subprocess.Popen):
    try:
        if p.poll() is None:
            p.kill()
    except OSError:
        pass


def own_process_tree():
    """Coloca este processo em um Job Object que encerra todos os filhos quando ele morre."""
    global _job_handle
    if sys.platform != "win32" or _job_handle:
        return
    from ctypes import wintypes as w

    class Basic(ctypes.Structure):
        _fields_ = [("a", ctypes.c_int64), ("b", ctypes.c_int64), ("LimitFlags", w.DWORD),
                    ("c", ctypes.c_size_t), ("d", ctypes.c_size_t), ("e", w.DWORD),
                    ("f", ctypes.c_size_t), ("g", w.DWORD), ("h", w.DWORD)]

    class Ext(ctypes.Structure):
        _fields_ = [("Basic", Basic), ("io", ctypes.c_uint64 * 6), ("m", ctypes.c_size_t * 4)]

    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype = w.HANDLE
    k.CreateJobObjectW.argtypes = [ctypes.c_void_p, w.LPCWSTR]
    k.GetCurrentProcess.restype = w.HANDLE
    k.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]
    k.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
    job = k.CreateJobObjectW(None, None)
    info = Ext()
    info.Basic.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    ok = k.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))
    if ok and k.AssignProcessToJobObject(job, k.GetCurrentProcess()):
        _job_handle = job
    else:
        log.warning("Job Object indisponível: %s", ctypes.get_last_error())


def popen(args: Sequence[str], **kw) -> subprocess.Popen:
    log.info("exec %s", subprocess.list2cmdline([str(a) for a in args])[:1500])
    try:
        return subprocess.Popen([str(a) for a in args], creationflags=NO_WINDOW, **kw)
    except FileNotFoundError as e:
        raise AutocutError("Um componente do AvinCut IA não foi encontrado. Reinstale o aplicativo.",
                           f"{args[0]}: {e}") from e


class StderrTail:
    """Drena o stderr em segundo plano para o pipe nunca travar e guarda o final para diagnóstico."""

    def __init__(self, stream):
        self.lines: deque[str] = deque(maxlen=60)
        self._t = threading.Thread(target=self._run, args=(stream,), daemon=True)
        self._t.start()

    def _run(self, stream):
        for raw in iter(stream.readline, b""):
            self.lines.append(raw.decode("utf-8", "replace").rstrip())
        stream.close()

    def text(self) -> str:
        self._t.join(2)
        return "\n".join(self.lines)


def run(args: Sequence[str], cancel: CancelToken | None = None, timeout: float | None = None,
        on_line: Callable[[str], None] | None = None) -> tuple[int, str, str]:
    """Executa até o fim. Retorna (código, stdout, final do stderr)."""
    p = popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if cancel:
        cancel.attach(p)
    tail = StderrTail(p.stderr)
    timer = threading.Timer(timeout, kill, (p,)) if timeout else None
    if timer:
        timer.start()
    out: list[str] = []
    try:
        for raw in iter(p.stdout.readline, b""):
            line = raw.decode("utf-8", "replace").rstrip()
            if on_line:
                on_line(line)
            else:
                out.append(line)
        code = p.wait()
    finally:
        if timer:
            timer.cancel()
        kill(p)
        p.stdout.close()
        if cancel:
            cancel.detach(p)
    if cancel:
        cancel.check()
    return code, "\n".join(out), tail.text()
