from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class MissionStore:
    """Small durable operational store for Kural mission/session state."""

    def __init__(self, path: str | None = None) -> None:
        raw = path or os.getenv("KURAL_DB_PATH", "./data/kural.db")
        self.path = Path(raw)
        if self.path != Path(":memory:"):
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init()

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path, timeout=10)

    def _init(self) -> None:
        with self._connect() as db:
            db.execute(
                """CREATE TABLE IF NOT EXISTS missions (
                    mission_id TEXT PRIMARY KEY,
                    mission_type TEXT NOT NULL,
                    session_id TEXT,
                    status TEXT NOT NULL,
                    snapshot_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )"""
            )
            db.execute(
                """CREATE INDEX IF NOT EXISTS idx_missions_session
                   ON missions(session_id, updated_at DESC)"""
            )
            db.commit()

    def save(self, mission_id: str, mission_type: str, status: str,
             snapshot: dict[str, Any], session_id: str | None = None) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as db:
            db.execute(
                """INSERT INTO missions
                   (mission_id, mission_type, session_id, status, snapshot_json, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?)
                   ON CONFLICT(mission_id) DO UPDATE SET
                     mission_type=excluded.mission_type,
                     session_id=COALESCE(excluded.session_id, missions.session_id),
                     status=excluded.status,
                     snapshot_json=excluded.snapshot_json,
                     updated_at=excluded.updated_at""",
                (mission_id, mission_type, session_id, status,
                 json.dumps(snapshot, ensure_ascii=False), now),
            )
            db.commit()

    def get(self, mission_id: str) -> dict[str, Any] | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT mission_type, session_id, status, snapshot_json FROM missions WHERE mission_id=?",
                (mission_id,),
            ).fetchone()
        if not row:
            return None
        return {
            "mission_type": row[0],
            "session_id": row[1],
            "status": row[2],
            "snapshot": json.loads(row[3]),
        }

    def list_for_session(self, session_id: str, limit: int = 10) -> list[dict[str, Any]]:
        with self._connect() as db:
            rows = db.execute(
                """SELECT mission_id, mission_type, session_id, status, snapshot_json, updated_at
                   FROM missions WHERE session_id=?
                   ORDER BY updated_at DESC LIMIT ?""",
                (session_id, limit),
            ).fetchall()
        return [
            {
                "mission_id": r[0],
                "mission_type": r[1],
                "session_id": r[2],
                "status": r[3],
                "snapshot": json.loads(r[4]),
                "updated_at": r[5],
            }
            for r in rows
        ]

    def find_by_call_sid(self, call_sid: str) -> dict[str, Any] | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT mission_id, mission_type, session_id, status, snapshot_json FROM missions WHERE snapshot_json LIKE ? LIMIT 1",
                (f"%\"call_sid\": \"{call_sid}\"%",),
            ).fetchone()
        if not row:
            return None
        return {
            "mission_id": row[0], "mission_type": row[1], "session_id": row[2],
            "status": row[3], "snapshot": json.loads(row[4]),
        }

    def active_for_session(self, session_id: str) -> dict[str, Any] | None:
        rows = self.list_for_session(session_id, 10)
        terminal = {"COMMITTED", "CANCELLED", "failed", "done"}
        for row in rows:
            if row["status"] not in terminal:
                return row
        return rows[0] if rows else None
