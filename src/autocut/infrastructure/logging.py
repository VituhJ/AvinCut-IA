import logging
from logging.handlers import RotatingFileHandler

from .paths import logs_dir


def setup_logging(name: str) -> logging.Logger:
    """Log local rotativo. Nada é enviado para fora do computador."""
    log = logging.getLogger("autocut")
    if not log.handlers:
        h = RotatingFileHandler(logs_dir() / f"{name}.log", maxBytes=2_000_000, backupCount=3,
                                encoding="utf-8", delay=True)
        h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        log.addHandler(h)
        log.setLevel(logging.INFO)
    return log
