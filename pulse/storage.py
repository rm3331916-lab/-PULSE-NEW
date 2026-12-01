"""SQLite storage for lightweight persistent bot state."""

import sqlite3
from pathlib import Path
from threading import Lock


class Storage:
    def __init__(self, path: str = "data/pulse.sqlite3") -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = Lock()
        with self._connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("""CREATE TABLE IF NOT EXISTS settings (
                chat_id INTEGER NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL,
                PRIMARY KEY(chat_id, key))""")

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        return db

    def get_setting(self, chat_id: int, key: str, default: str | None = None) -> str | None:
        with self._lock, self._connect() as db:
            row = db.execute("SELECT value FROM settings WHERE chat_id=? AND key=?", (chat_id, key)).fetchone()
            return row["value"] if row else default

    def set_setting(self, chat_id: int, key: str, value: str) -> None:
        with self._lock, self._connect() as db:
            db.execute("INSERT INTO settings(chat_id,key,value) VALUES(?,?,?) "
                       "ON CONFLICT(chat_id,key) DO UPDATE SET value=excluded.value",
                       (chat_id, key, value))
