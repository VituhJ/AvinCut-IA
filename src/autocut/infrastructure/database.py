import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

from .paths import db_path

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS recent(path TEXT PRIMARY KEY, name TEXT, media TEXT, opened TEXT);
CREATE TABLE IF NOT EXISTS sessions(project_id TEXT PRIMARY KEY, name TEXT, autosave TEXT,
    project_path TEXT, updated TEXT);
"""


@contextmanager
def connect():
    c = sqlite3.connect(db_path(), timeout=5)
    try:
        c.executescript(SCHEMA)
        with c:
            yield c
    finally:
        c.close()


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def get_setting(key: str, default=None):
    with connect() as c:
        r = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    try:
        return json.loads(r[0]) if r else default
    except ValueError:
        return default


def set_setting(key: str, value):
    with connect() as c:
        c.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", (key, json.dumps(value)))


def add_recent(path: str, name: str, media: str):
    with connect() as c:
        c.execute("INSERT OR REPLACE INTO recent VALUES(?,?,?,?)", (path, name, media, _now()))


def remove_recent(path: str):
    with connect() as c:
        c.execute("DELETE FROM recent WHERE path=?", (path,))


def recents(limit: int = 8) -> list[tuple]:
    with connect() as c:
        return c.execute("SELECT path,name,media,opened FROM recent ORDER BY opened DESC LIMIT ?",
                         (limit,)).fetchall()


def open_session(pid: str, name: str, autosave: str, project_path: str):
    with connect() as c:
        c.execute("INSERT OR REPLACE INTO sessions VALUES(?,?,?,?,?)",
                  (pid, name, autosave, project_path, _now()))


def close_session(pid: str):
    with connect() as c:
        c.execute("DELETE FROM sessions WHERE project_id=?", (pid,))


def crashed_sessions() -> list[tuple]:
    """Sessões que não foram encerradas normalmente: candidatas à recuperação."""
    with connect() as c:
        return c.execute("SELECT project_id,name,autosave,project_path,updated FROM sessions "
                         "ORDER BY updated DESC").fetchall()
