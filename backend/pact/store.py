"""Persistencia SQLite + audit trail encadenado por hash.

Cada evento guarda el SHA-256 del evento anterior. Esto hace el registro
*tamper-evident* (una alteración rompe la cadena y /audit/verify la detecta);
NO lo hace inmutable: quien controla la base puede reescribirla completa.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS mandates (id TEXT PRIMARY KEY, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS executions (id TEXT PRIMARY KEY, mandate_id TEXT NOT NULL,
  body TEXT NOT NULL, report TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS audit (seq INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL,
  actor TEXT NOT NULL, action TEXT NOT NULL, ref TEXT NOT NULL, detail TEXT NOT NULL,
  prev_hash TEXT NOT NULL, hash TEXT NOT NULL);
"""
GENESIS = "0" * 64


class Store:
    def __init__(self, path: str | Path = ":memory:") -> None:
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.executescript(SCHEMA)

    # --- genérico ---
    def put(self, table: str, key: str, body: dict[str, Any], **extra: str) -> None:
        cols = ["id", "body", *extra.keys()]
        vals = [key, json.dumps(body, default=str), *extra.values()]
        self.db.execute(
            f"INSERT OR REPLACE INTO {table} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", vals
        )
        self.db.commit()

    def get(self, table: str, key: str) -> dict[str, Any] | None:
        row = self.db.execute(f"SELECT * FROM {table} WHERE id=?", (key,)).fetchone()
        if not row:
            return None
        names = [d[0] for d in self.db.execute(f"SELECT * FROM {table} LIMIT 0").description]
        return {n: (json.loads(v) if n in ("body", "report") else v) for n, v in zip(names, row)}

    def all(self, table: str) -> list[dict[str, Any]]:
        ids = [r[0] for r in self.db.execute(f"SELECT id FROM {table}").fetchall()]
        return [self.get(table, i) for i in ids]  # type: ignore[misc]

    # --- auditoría ---
    @staticmethod
    def _hash(prev: str, ts: str, actor: str, action: str, ref: str, detail: str) -> str:
        return hashlib.sha256("|".join([prev, ts, actor, action, ref, detail]).encode()).hexdigest()

    def log(self, actor: str, action: str, ref: str, detail: str = "") -> None:
        last = self.db.execute("SELECT hash FROM audit ORDER BY seq DESC LIMIT 1").fetchone()
        prev = last[0] if last else GENESIS
        ts = datetime.now(timezone.utc).isoformat()
        h = self._hash(prev, ts, actor, action, ref, detail)
        self.db.execute(
            "INSERT INTO audit (ts,actor,action,ref,detail,prev_hash,hash) VALUES (?,?,?,?,?,?,?)",
            (ts, actor, action, ref, detail, prev, h),
        )
        self.db.commit()

    def audit(self) -> list[dict[str, Any]]:
        cur = self.db.execute("SELECT seq,ts,actor,action,ref,detail,prev_hash,hash FROM audit ORDER BY seq")
        names = [d[0] for d in cur.description]
        return [dict(zip(names, r)) for r in cur.fetchall()]

    def verify_chain(self) -> tuple[bool, int | None]:
        prev = GENESIS
        for e in self.audit():
            expected = self._hash(prev, e["ts"], e["actor"], e["action"], e["ref"], e["detail"])
            if e["prev_hash"] != prev or e["hash"] != expected:
                return False, e["seq"]
            prev = e["hash"]
        return True, None
