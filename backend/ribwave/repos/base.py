"""发射台库连接。

每次进入 with 都保证表存在。提交或回滚由退出时决定，
调用方不要在外面再关一次。
"""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS staff (
    id INTEGER PRIMARY KEY,
    badge TEXT NOT NULL UNIQUE,
    display_name TEXT NOT NULL,
    pin_hash TEXT NOT NULL,
    desk TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS session_tokens (
    token TEXT PRIMARY KEY,
    staff_id INTEGER NOT NULL,
    badge TEXT NOT NULL,
    issued_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    FOREIGN KEY (staff_id) REFERENCES staff(id)
);

CREATE TABLE IF NOT EXISTS pi_catalog (
    pi_hex TEXT PRIMARY KEY,
    call_name TEXT NOT NULL,
    country_ecc TEXT NOT NULL,
    coverage TEXT NOT NULL,
    site_code TEXT NOT NULL,
    licensed_erp_w INTEGER NOT NULL,
    af_method TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS incoming_reels (
    id INTEGER PRIMARY KEY,
    reel_no TEXT NOT NULL,
    hex_body TEXT NOT NULL,
    note TEXT NOT NULL,
    badge TEXT NOT NULL,
    received_at TEXT NOT NULL,
    verdict TEXT NOT NULL,
    pi_hex TEXT NOT NULL,
    group_label TEXT NOT NULL,
    ps_text TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS on_air_slots (
    id INTEGER PRIMARY KEY,
    reel_id INTEGER NOT NULL,
    pi_hex TEXT NOT NULL,
    group_code TEXT NOT NULL,
    group_type INTEGER NOT NULL,
    version TEXT NOT NULL,
    pty INTEGER NOT NULL,
    pty_name TEXT NOT NULL,
    tp INTEGER NOT NULL,
    ta INTEGER NOT NULL,
    music INTEGER NOT NULL,
    segment_addr INTEGER NOT NULL,
    segment_text TEXT NOT NULL,
    af_codes TEXT NOT NULL,
    af_text TEXT NOT NULL,
    encoder_lane TEXT NOT NULL,
    crc_mode TEXT NOT NULL,
    aired_at TEXT NOT NULL,
    FOREIGN KEY (reel_id) REFERENCES incoming_reels(id)
);

CREATE TABLE IF NOT EXISTS reject_pile (
    id INTEGER PRIMARY KEY,
    reel_id INTEGER NOT NULL,
    reason_code TEXT NOT NULL,
    reason_text TEXT NOT NULL,
    pi_hex TEXT NOT NULL,
    hex_body TEXT NOT NULL,
    piled_at TEXT NOT NULL,
    FOREIGN KEY (reel_id) REFERENCES incoming_reels(id)
);

CREATE TABLE IF NOT EXISTS tx_power (
    id INTEGER PRIMARY KEY,
    site_code TEXT NOT NULL,
    site_name TEXT NOT NULL,
    needle_w INTEGER NOT NULL,
    licensed_w INTEGER NOT NULL,
    reflected_w INTEGER NOT NULL,
    vswr_x100 INTEGER NOT NULL,
    alarm TEXT NOT NULL,
    sampled_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_reels_time ON incoming_reels(received_at);
CREATE INDEX IF NOT EXISTS ix_air_pi ON on_air_slots(pi_hex, aired_at);
CREATE INDEX IF NOT EXISTS ix_session_exp ON session_tokens(expires_at);
CREATE INDEX IF NOT EXISTS ix_power_site ON tx_power(site_code, sampled_at);
"""


def row_dict(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    return {key: row[key] for key in row.keys()}


class DeskConnection:
    # 每个库文件只建一次表：高并发推进时不必让每笔连接都重跑整套
    # CREATE TABLE/INDEX，把写锁内的开销压到最小。
    _schema_locks: dict[str, threading.Lock] = {}
    _schema_ready: set[str] = set()
    _registry_lock = threading.Lock()

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._con: sqlite3.Connection | None = None
        self._schema_key = str(self.path.resolve())

    @classmethod
    def _lock_for(cls, key: str) -> threading.Lock:
        with cls._registry_lock:
            lock = cls._schema_locks.get(key)
            if lock is None:
                lock = threading.Lock()
                cls._schema_locks[key] = lock
            return lock

    def _ensure_schema(self, con: sqlite3.Connection) -> None:
        if self._schema_key in self._schema_ready:
            return
        with self._lock_for(self._schema_key):
            if self._schema_key not in self._schema_ready:
                con.executescript(SCHEMA)
                self._schema_ready.add(self._schema_key)

    def __enter__(self) -> DeskConnection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._con = sqlite3.connect(self.path, timeout=30.0)
        self._con.row_factory = sqlite3.Row
        # WAL 让推进（写）和看板（读）不互相挡；busy_timeout 让并发写入
        # 排队等锁而不是立刻抛 database is locked，压测下进程不崩。
        self._con.execute("PRAGMA journal_mode = WAL")
        self._con.execute("PRAGMA busy_timeout = 30000")
        self._con.execute("PRAGMA synchronous = NORMAL")
        self._con.execute("PRAGMA foreign_keys = ON")
        self._ensure_schema(self._con)
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        if self._con is None:
            return False
        try:
            if exc_type is None:
                self._con.commit()
            else:
                self._con.rollback()
        finally:
            self._con.close()
            self._con = None
        return False

    @property
    def raw(self) -> sqlite3.Connection:
        if self._con is None:
            raise RuntimeError("连接还没打开")
        return self._con

    def execute(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        return self.raw.execute(sql, params)

    def one(self, sql: str, params: tuple = ()) -> dict | None:
        return row_dict(self.execute(sql, params).fetchone())

    def all(self, sql: str, params: tuple = ()) -> list[dict]:
        return [row_dict(row) or {} for row in self.execute(sql, params).fetchall()]
