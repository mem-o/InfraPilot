import json
import shutil
import sqlite3
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterable, Sequence

from app_config import DEFAULT_DATABASE_TEMPLATE_PATH, DEFAULT_MONTHLY_BUDGET, DEFAULT_RISK_THRESHOLD, LOCAL_DATABASE_PATH


SETTING_MONTHLY_BUDGET = "monthly_budget"
SETTING_RISK_THRESHOLD = "risk_threshold"
DEFAULT_SETTINGS = {
    SETTING_MONTHLY_BUDGET: str(DEFAULT_MONTHLY_BUDGET),
    SETTING_RISK_THRESHOLD: str(DEFAULT_RISK_THRESHOLD),
}


def _now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _parse_timestamp(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        try:
            return datetime.strptime(value, "%Y-%m-%d %H:%M:%S")
        except ValueError:
            return None


class LocalStorage:
    def __init__(self, db_path: str | Path = LOCAL_DATABASE_PATH) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        should_seed_from_template = self.db_path == LOCAL_DATABASE_PATH and self.db_path != DEFAULT_DATABASE_TEMPLATE_PATH
        if not self.db_path.exists() and should_seed_from_template and DEFAULT_DATABASE_TEMPLATE_PATH.exists():
            shutil.copy2(DEFAULT_DATABASE_TEMPLATE_PATH, self.db_path)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys=ON")
        self.initialize()

    def initialize(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS inspections (
                    id TEXT PRIMARY KEY,
                    scene_type TEXT,
                    source_path TEXT,
                    file_name TEXT,
                    offline_mode INTEGER,
                    defect_count INTEGER,
                    max_confidence REAL,
                    avg_confidence REAL,
                    severity_score INTEGER,
                    severity_level TEXT,
                    dominant_label TEXT,
                    labels_json TEXT,
                    status TEXT,
                    created_at TEXT
                );

                CREATE TABLE IF NOT EXISTS decisions (
                    id TEXT PRIMARY KEY,
                    plan_id TEXT,
                    plan_name TEXT,
                    linked_inspection_ids TEXT,
                    estimated_cost INTEGER,
                    risk_reduction INTEGER,
                    priority INTEGER,
                    dispatch_text_path TEXT,
                    dispatch_csv_path TEXT,
                    created_at TEXT
                );

                CREATE TABLE IF NOT EXISTS ai_analyses (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    snapshot_json TEXT NOT NULL,
                    analysis_json TEXT NOT NULL,
                    model TEXT NOT NULL,
                    usage_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )
            self._ensure_columns(
                "decisions",
                {
                    "dispatch_text_path": "TEXT",
                    "dispatch_csv_path": "TEXT",
                },
            )
            for key, value in DEFAULT_SETTINGS.items():
                self._conn.execute(
                    "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                    (key, value),
                )
            self._conn.commit()

    def _ensure_columns(self, table_name: str, columns: dict[str, str]) -> None:
        existing_columns = {
            str(row["name"])
            for row in self._conn.execute(f"PRAGMA table_info({table_name})").fetchall()
        }
        for column_name, column_type in columns.items():
            if column_name not in existing_columns:
                self._conn.execute(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {column_type}")

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def get_setting(self, key: str, default: str | None = None) -> str | None:
        with self._lock:
            row = self._conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        if row is None:
            return default
        return str(row["value"])

    def get_setting_int(self, key: str, default: int) -> int:
        raw_value = self.get_setting(key, str(default))
        try:
            return int(raw_value) if raw_value is not None else default
        except (TypeError, ValueError):
            return default

    def set_setting(self, key: str, value: Any) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO settings (key, value)
                VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (key, str(value)),
            )
            self._conn.commit()

    def get_settings_snapshot(self) -> dict[str, int]:
        return {
            SETTING_MONTHLY_BUDGET: self.get_setting_int(SETTING_MONTHLY_BUDGET, DEFAULT_MONTHLY_BUDGET),
            SETTING_RISK_THRESHOLD: self.get_setting_int(SETTING_RISK_THRESHOLD, DEFAULT_RISK_THRESHOLD),
        }

    def _decision_snapshot(self, conn) -> dict:
        """Called with one read/write transaction, never migrates infrastructure."""
        from services.infra import schema
        from services.infra.contracts import canonical_json, content_hash
        from services.infra.repository import InfraRepository, LEGACY_TABLES
        raw={r['key']:r['value'] for r in conn.execute('SELECT key,value FROM settings')}
        settings={}
        for name,default in ((SETTING_MONTHLY_BUDGET,DEFAULT_MONTHLY_BUDGET),(SETTING_RISK_THRESHOLD,DEFAULT_RISK_THRESHOLD)):
            try: settings[name]=int(raw.get(name,default))
            except (TypeError,ValueError): settings[name]=default
        cutoff=(datetime.now()-timedelta(days=30)).strftime('%Y-%m-%d %H:%M:%S')
        inspections=[dict(r) for r in conn.execute(
            "SELECT * FROM inspections WHERE created_at>=? AND status='new' ORDER BY severity_score DESC,created_at DESC",(cutoff,))]
        needs_migration=schema.current_version(conn)!=schema.VERSION
        if needs_migration:
            state={}
            for table in LEGACY_TABLES:
                rows=[dict(r) for r in conn.execute('SELECT * FROM '+table)]
                state[table]=sorted(rows,key=canonical_json)
            target_hash=content_hash(state)
        else:
            target_hash=InfraRepository(self.db_path)._snapshot_hash(conn)
        return {'settings':settings,'inspections':inspections,'target_hash':target_hash,
                'needs_migration':needs_migration,'cutoff':cutoff}

    def decision_snapshot(self) -> dict:
        """Bind displayed settings, 30-day/new records and whole-state hash.

        A legacy-only database can still render its dashboard. Its preview hash
        cannot dispatch until an explicit backup-first migration and redisplay.
        """
        with self._lock:
            self._conn.execute('BEGIN')
            try:
                result=self._decision_snapshot(self._conn)
                self._conn.commit()
                return result
            except BaseException:
                self._conn.rollback()
                raise

    @staticmethod
    def _to_json_text(value: Any) -> str:
        if isinstance(value, str):
            return value
        return json.dumps(value, ensure_ascii=False)

    def save_inspection(self, record: dict[str, Any]) -> dict[str, Any]:
        payload = {
            "id": record.get("id") or f"检测{datetime.now().strftime('%Y%m%d%H%M%S%f')}",
            "scene_type": record.get("scene_type", ""),
            "source_path": record.get("source_path", ""),
            "file_name": record.get("file_name", ""),
            "offline_mode": int(bool(record.get("offline_mode", 0))),
            "defect_count": int(record.get("defect_count", 0)),
            "max_confidence": float(record.get("max_confidence", 0.0)),
            "avg_confidence": float(record.get("avg_confidence", 0.0)),
            "severity_score": int(record.get("severity_score", 0)),
            "severity_level": record.get("severity_level", "低"),
            "dominant_label": record.get("dominant_label", "未发现病害"),
            "labels_json": self._to_json_text(record.get("labels_json", {})),
            "status": record.get("status", "new"),
            "created_at": record.get("created_at", _now_text()),
        }
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO inspections (
                    id, scene_type, source_path, file_name, offline_mode, defect_count,
                    max_confidence, avg_confidence, severity_score, severity_level,
                    dominant_label, labels_json, status, created_at
                ) VALUES (
                    :id, :scene_type, :source_path, :file_name, :offline_mode, :defect_count,
                    :max_confidence, :avg_confidence, :severity_score, :severity_level,
                    :dominant_label, :labels_json, :status, :created_at
                )
                """,
                payload,
            )
            self._conn.commit()
        return payload

    def list_inspections(
        self,
        *,
        days: int | None = None,
        status: str | None = None,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []

        if days is not None:
            cutoff = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
            clauses.append("created_at >= ?")
            params.append(cutoff)
        if status is not None:
            clauses.append("status = ?")
            params.append(status)

        sql = "SELECT * FROM inspections"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY severity_score DESC, created_at DESC"
        if limit is not None:
            sql += f" LIMIT {int(limit)}"

        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [dict(row) for row in rows]

    def get_daily_max_severity(self, days: int = 7) -> dict[str, Any]:
        today = datetime.now().date()
        start_day = today - timedelta(days=max(days - 1, 0))
        buckets: dict[str, dict[str, Any]] = {}
        for index in range(days):
            current_day = start_day + timedelta(days=index)
            buckets[current_day.isoformat()] = {
                "label": current_day.strftime("%m-%d"),
                "max_severity": 0,
            }

        has_records = False
        for row in self.list_inspections(days=days):
            parsed = _parse_timestamp(row.get("created_at"))
            if parsed is None:
                continue
            day_key = parsed.date().isoformat()
            if day_key not in buckets:
                continue
            has_records = True
            buckets[day_key]["max_severity"] = max(
                buckets[day_key]["max_severity"],
                int(row.get("severity_score") or 0),
            )

        return {
            "has_records": has_records,
            "points": list(buckets.values()),
        }

    def save_decision(self, record: dict[str, Any]) -> dict[str, Any]:
        payload = {
            "id": record.get("id") or f"决策{datetime.now().strftime('%Y%m%d%H%M%S%f')}",
            "plan_id": record.get("plan_id", ""),
            "plan_name": record.get("plan_name", ""),
            "linked_inspection_ids": self._to_json_text(record.get("linked_inspection_ids", [])),
            "estimated_cost": int(record.get("estimated_cost", 0)),
            "risk_reduction": int(record.get("risk_reduction", 0)),
            "priority": int(record.get("priority", 0)),
            "dispatch_text_path": record.get("dispatch_text_path", ""),
            "dispatch_csv_path": record.get("dispatch_csv_path", ""),
            "created_at": record.get("created_at", _now_text()),
        }
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO decisions (
                    id, plan_id, plan_name, linked_inspection_ids,
                    estimated_cost, risk_reduction, priority,
                    dispatch_text_path, dispatch_csv_path, created_at
                ) VALUES (
                    :id, :plan_id, :plan_name, :linked_inspection_ids,
                    :estimated_cost, :risk_reduction, :priority,
                    :dispatch_text_path, :dispatch_csv_path, :created_at
                )
                """,
                payload,
            )
            self._conn.commit()
        return payload

    def mark_inspections_status(self, inspection_ids: Sequence[str], status: str) -> int:
        ids = [item for item in inspection_ids if item]
        if not ids:
            return 0

        placeholders = ", ".join("?" for _ in ids)
        params: list[Any] = [status, *ids]
        with self._lock:
            cursor = self._conn.execute(
                f"UPDATE inspections SET status = ? WHERE id IN ({placeholders})",
                params,
            )
            self._conn.commit()
        return cursor.rowcount

    def list_decisions(self, limit: int | None = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM decisions ORDER BY created_at DESC"
        if limit is not None:
            sql += f" LIMIT {int(limit)}"
        with self._lock:
            rows = self._conn.execute(sql).fetchall()
        return [dict(row) for row in rows]

    def save_ai_analysis(self, snapshot: dict, result: dict) -> dict:
        created_at = result.get("created_at") or _now_text()
        with self._lock:
            cursor = self._conn.execute(
                """INSERT INTO ai_analyses
                   (snapshot_json, analysis_json, model, usage_json, created_at)
                   VALUES (?, ?, ?, ?, ?)""",
                (self._to_json_text(snapshot), self._to_json_text(result["analysis"]),
                 result["model"], self._to_json_text(result.get("usage", {})), created_at),
            )
            self._conn.commit()
        return {"id": cursor.lastrowid, "snapshot": snapshot, "analysis": result["analysis"],
                "model": result["model"], "usage": result.get("usage", {}), "created_at": created_at}

    def list_ai_analyses(self, limit: int = 20) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM ai_analyses ORDER BY id DESC LIMIT ?", (max(0, int(limit)),)
            ).fetchall()
        return [
            {"id": row["id"], "snapshot": json.loads(row["snapshot_json"]),
             "analysis": json.loads(row["analysis_json"]), "model": row["model"],
             "usage": json.loads(row["usage_json"]), "created_at": row["created_at"]}
            for row in rows
        ]
