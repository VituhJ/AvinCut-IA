"""Fila de trabalhos em processo separado. A interface nunca processa mídia pesada."""
import json
import logging
import os
import uuid
from collections import deque
from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import QElapsedTimer, QObject, QProcess, QProcessEnvironment, QTimer, Signal

from ..infrastructure import paths

log = logging.getLogger("autocut.ui")


@dataclass
class Job:
    payload: dict
    on_done: Callable[[object], None]
    on_error: Callable[[str, str], None] | None = None
    on_cancel: Callable[[], None] | None = None
    quiet: bool = False


class WorkerClient(QObject):
    progress = Signal(str, str, float, float)      # estado, etapa, fração da etapa, fração total
    started = Signal(object)
    finished = Signal(str, str)                    # estado final, mensagem

    def __init__(self, parent=None):
        super().__init__(parent)
        self.queue: deque[Job] = deque()
        self.job: Job | None = None
        self.proc: QProcess | None = None
        self.clock = QElapsedTimer()
        self._buf = b""
        self._final: dict | None = None
        self._file = None
        self._killer = QTimer(self, singleShot=True, interval=6000, timeout=self._kill)

    @property
    def busy(self) -> bool:
        return self.job is not None

    def kind(self) -> str:
        return self.job.payload["kind"] if self.job else ""

    def submit(self, job: Job):
        self.queue.append(job)
        self._next()

    def _next(self):
        if self.job or not self.queue:
            return
        self.job = self.queue.popleft()
        self._buf, self._final = b"", None
        self._file = paths.tmp_dir() / f"job_{uuid.uuid4().hex}.json"
        self._file.write_text(json.dumps(self.job.payload, ensure_ascii=False), "utf-8")
        cmd = [*paths.worker_command(), "worker", str(self._file)]
        p = self.proc = QProcess(self)
        env = QProcessEnvironment.systemEnvironment()
        if not paths.is_frozen():
            env.insert("PYTHONPATH", str(paths.resource_root() / "src"))
        env.insert("AUTOCUT_HOME", str(paths.data_root()))
        env.insert("PYTHONUTF8", "1")
        p.setProcessEnvironment(env)
        p.readyReadStandardOutput.connect(self._read)
        p.readyReadStandardError.connect(lambda: log.info("worker: %s", bytes(p.readAllStandardError()).decode("utf-8", "replace")[:2000]))
        p.finished.connect(lambda code, status: self._ended(p, code))
        p.errorOccurred.connect(lambda e: self._ended(p, -1) if e == QProcess.ProcessError.FailedToStart else None)
        self.clock.start()
        self.started.emit(self.job)
        p.start(cmd[0], cmd[1:])

    def _read(self):
        self._buf += bytes(self.proc.readAllStandardOutput())
        *lines, self._buf = self._buf.split(b"\n")
        for raw in lines:
            try:
                m = json.loads(raw)
            except ValueError:
                continue
            if m.get("event") == "progress":
                self.progress.emit(m["state"], m["label"], m["stage"], m["total"])
            else:
                self._final = m

    def _ended(self, p: QProcess, code: int):
        if p is not self.proc:
            return
        self._read()
        self._killer.stop()
        job, fin = self.job, self._final
        cancelled = self._cancelling = getattr(self, "_cancelling", False)
        self.proc, self.job, self._cancelling = None, None, False
        p.deleteLater()
        try:
            os.unlink(self._file)
        except OSError:
            pass
        if fin and fin["event"] == "done":
            self.finished.emit("concluído", "")
            job.on_done(fin["result"])
        elif cancelled or fin and fin["event"] == "cancelled":
            self.finished.emit("cancelado", "")
            if job.on_cancel:
                job.on_cancel()
        else:
            msg = fin["message"] if fin else "O processamento foi interrompido inesperadamente. Tente de novo."
            detail = fin.get("detail", "") if fin else f"código {code}"
            log.error("%s | %s", msg, detail)
            self.finished.emit("erro", msg)
            if job.on_error:
                job.on_error(msg, detail)
        self._next()

    def cancel(self, clear_queue: bool = True):
        if clear_queue:
            self.queue.clear()
        if self.proc:
            self._cancelling = True
            self.proc.write(b"cancel\n")
            self._killer.start()

    def _kill(self):
        if self.proc:
            self.proc.kill()          # o Job Object do worker encerra também os FFmpeg filhos

    def shutdown(self):
        self.queue.clear()
        if self.proc:
            p, self.proc, self.job = self.proc, None, None
            p.write(b"cancel\n")
            if not p.waitForFinished(2500):
                p.kill()
                p.waitForFinished(1000)
