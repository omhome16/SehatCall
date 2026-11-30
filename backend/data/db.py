"""SQLite WAL persistence store for SehatCall v2.0."""

from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")


def now_ist_iso() -> str:
    return datetime.now(IST).isoformat(timespec="seconds")


def today_ist_date() -> str:
    return datetime.now(IST).strftime("%Y-%m-%d")


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS patients (
    patient_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    aliases_json TEXT NOT NULL DEFAULT '[]',
    age INTEGER NOT NULL,
    gender TEXT NOT NULL DEFAULT 'U',
    preferred_language TEXT NOT NULL DEFAULT 'hi-IN',
    line_id TEXT NOT NULL,
    shared_phone_owner TEXT NOT NULL DEFAULT 'Self',
    preferred_callback_window TEXT NOT NULL DEFAULT '19:00-20:00 IST',
    conditions_json TEXT NOT NULL DEFAULT '[]',
    next_opd_date_iso TEXT NOT NULL DEFAULT '',
    next_opd_date_display TEXT NOT NULL DEFAULT '',
    nearest_jan_aushadhi TEXT NOT NULL DEFAULT 'District Hospital Jan Aushadhi Kendra',
    source TEXT NOT NULL DEFAULT 'seeded',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_patients_line_id ON patients(line_id);

CREATE TABLE IF NOT EXISTS medicines (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    patient_id TEXT NOT NULL REFERENCES patients(patient_id) ON DELETE CASCADE,
    generic_name TEXT NOT NULL,
    dosage_text TEXT NOT NULL DEFAULT '',
    visual_cue_hi TEXT NOT NULL DEFAULT 'goli',
    visual_cue_mr TEXT NOT NULL DEFAULT 'goli',
    meal_anchor_hi TEXT NOT NULL DEFAULT 'khane ke baad',
    meal_anchor_mr TEXT NOT NULL DEFAULT 'jevananantar',
    days_left INTEGER NOT NULL DEFAULT 14,
    fasting_hypoglycemia_risk INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS lab_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    patient_id TEXT NOT NULL REFERENCES patients(patient_id) ON DELETE CASCADE,
    test_name TEXT NOT NULL,
    previous_value TEXT NOT NULL DEFAULT '',
    current_value TEXT NOT NULL,
    unit TEXT NOT NULL DEFAULT '',
    trend TEXT NOT NULL DEFAULT 'stable',
    plain_hi TEXT NOT NULL DEFAULT '',
    plain_mr TEXT NOT NULL DEFAULT '',
    measured_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS calls (
    call_id TEXT PRIMARY KEY,
    line_id TEXT NOT NULL,
    direction TEXT NOT NULL DEFAULT 'outbound',
    caller_role TEXT NOT NULL DEFAULT 'unknown',
    verified_patient_id TEXT REFERENCES patients(patient_id),
    language TEXT NOT NULL DEFAULT 'hi-IN',
    playback_speed REAL NOT NULL DEFAULT 0.9,
    current_state TEXT NOT NULL DEFAULT 'S1_GREETING_LANG_LOCK',
    call_status TEXT NOT NULL DEFAULT 'in_progress',
    adherence_status TEXT NOT NULL DEFAULT 'unknown',
    missed_days INTEGER NOT NULL DEFAULT 0,
    teach_back_status TEXT NOT NULL DEFAULT 'not_attempted',
    summary_note TEXT NOT NULL DEFAULT '',
    started_at TEXT NOT NULL,
    ended_at TEXT
);

CREATE TABLE IF NOT EXISTS call_turns (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    call_id TEXT NOT NULL REFERENCES calls(call_id) ON DELETE CASCADE,
    turn_id TEXT NOT NULL,
    fsm_state_before TEXT NOT NULL,
    fsm_state_after TEXT NOT NULL,
    input_source TEXT NOT NULL DEFAULT 'text',
    stt_provider TEXT NOT NULL DEFAULT 'none',
    llm_provider TEXT NOT NULL DEFAULT 'none',
    tts_provider TEXT NOT NULL DEFAULT 'none',
    normalizer_tags_json TEXT NOT NULL DEFAULT '[]',
    tool_calls_json TEXT NOT NULL DEFAULT '[]',
    safety_blocked INTEGER NOT NULL DEFAULT 0,
    safety_reason TEXT NOT NULL DEFAULT '',
    latency_ms_json TEXT NOT NULL DEFAULT '{}',
    response_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    UNIQUE(call_id, turn_id)
);

CREATE TABLE IF NOT EXISTS callback_requests (
    request_id TEXT PRIMARY KEY,
    call_id TEXT NOT NULL REFERENCES calls(call_id) ON DELETE CASCADE,
    line_id TEXT NOT NULL,
    patient_id TEXT REFERENCES patients(patient_id),
    requested_for_ist TEXT NOT NULL,
    caller_relation TEXT NOT NULL DEFAULT 'family',
    note TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'requested',
    idempotency_key TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS nurse_tickets (
    ticket_id TEXT PRIMARY KEY,
    call_id TEXT NOT NULL REFERENCES calls(call_id) ON DELETE CASCADE,
    patient_id TEXT REFERENCES patients(patient_id),
    line_id TEXT NOT NULL,
    reason TEXT NOT NULL,
    severity TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued',
    clinical_tags_json TEXT NOT NULL DEFAULT '[]',
    summary TEXT NOT NULL,
    dedup_key TEXT NOT NULL,
    episode_seq INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_nurse_tickets_dedup ON nurse_tickets(dedup_key, status);

CREATE TABLE IF NOT EXISTS family_messages (
    msg_id TEXT PRIMARY KEY,
    call_id TEXT NOT NULL REFERENCES calls(call_id) ON DELETE CASCADE,
    patient_id TEXT NOT NULL REFERENCES patients(patient_id),
    recipient_label TEXT NOT NULL,
    preview_text TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'simulated_sent',
    created_at TEXT NOT NULL
);
"""


class Database:
    """Thread-safe SQLite WAL store with atomic transactions and idempotency."""

    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=10.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        conn.execute("PRAGMA busy_timeout=5000;")
        return conn

    @contextmanager
    def transaction(self):
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            yield conn
            conn.execute("COMMIT;")
        except Exception:
            conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()

    def init_schema(self) -> None:
        conn = self._connect()
        try:
            conn.executescript(SCHEMA_SQL)
        finally:
            conn.close()

    def seed_if_empty(self, seed_path: str | Path) -> int:
        seed_file = Path(seed_path)
        if not seed_file.exists():
            return 0
        with self.transaction() as conn:
            existing = conn.execute("SELECT COUNT(*) FROM patients").fetchone()[0]
            if existing > 0:
                return 0
            profiles = json.loads(seed_file.read_text(encoding="utf-8"))
            now = now_ist_iso()
            for p in profiles:
                self._insert_patient_record(conn, p, now)
            return len(profiles)

    def reset_demo_state(self, seed_path: str | Path | None = None) -> dict[str, int]:
        """Clears all call activity and restores the pristine seeded roster.

        The database file itself is kept (so the WAL schema survives and no restart is
        needed). Seeded prior-call history is re-created, so the longitudinal-memory beat
        still works on the next call. Uploaded OPD patients are removed too.
        """
        removed: dict[str, int] = {}
        with self.transaction() as conn:
            for table in ("family_messages", "nurse_tickets", "callback_requests", "call_turns", "calls"):
                removed[table] = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                conn.execute(f"DELETE FROM {table}")  # fixed table names, not user input
            for table in ("lab_results", "medicines", "patients"):
                conn.execute(f"DELETE FROM {table}")
        removed["patients_reseeded"] = self.seed_if_empty(seed_path) if seed_path else 0
        return removed

    def _insert_patient_record(self, conn: sqlite3.Connection, p: dict[str, Any], now: str) -> None:
        conn.execute(
            """
            INSERT INTO patients (
                patient_id, name, aliases_json, age, gender, preferred_language,
                line_id, shared_phone_owner, preferred_callback_window,
                conditions_json, next_opd_date_iso, next_opd_date_display,
                nearest_jan_aushadhi, source, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                p["patient_id"],
                p["name"],
                json.dumps(p.get("aliases", [p["name"].lower()])),
                int(p["age"]),
                p.get("gender", "U"),
                p.get("preferred_language", "hi-IN"),
                p["line_id"],
                p.get("shared_phone_owner", "Self"),
                p.get("preferred_callback_window", "19:00-20:00 IST"),
                json.dumps(p.get("conditions", [])),
                p.get("next_opd_date_iso", ""),
                p.get("next_opd_date_display", p.get("next_opd_date", "")),
                p.get("nearest_jan_aushadhi", "Civil Hospital Jan Aushadhi Kendra"),
                p.get("source", "seeded"),
                now,
            ),
        )
        for med in p.get("medicines", []):
            conn.execute(
                """
                INSERT INTO medicines (
                    patient_id, generic_name, dosage_text, visual_cue_hi, visual_cue_mr,
                    meal_anchor_hi, meal_anchor_mr, days_left, fasting_hypoglycemia_risk, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    p["patient_id"],
                    med["generic_name"],
                    med.get("dosage_text", ""),
                    med.get("visual_cue_hi", "goli"),
                    med.get("visual_cue_mr", med.get("visual_cue_hi", "goli")),
                    med.get("meal_anchor_hi", "khane ke baad"),
                    med.get("meal_anchor_mr", med.get("meal_anchor_hi", "jevananantar")),
                    int(med.get("days_left", 14)),
                    1 if med.get("fasting_hypoglycemia_risk") else 0,
                    now,
                ),
            )
        lab = p.get("latest_lab")
        if lab:
            conn.execute(
                """
                INSERT INTO lab_results (
                    patient_id, test_name, previous_value, current_value,
                    unit, trend, plain_hi, plain_mr, measured_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    p["patient_id"],
                    lab["test_name"],
                    str(lab.get("previous_value", "")),
                    str(lab["current_value"]),
                    lab.get("unit", ""),
                    lab.get("trend", "stable"),
                    lab.get("plain_hi", ""),
                    lab.get("plain_mr", ""),
                    lab.get("measured_at", now),
                ),
            )
        for idx, hist in enumerate(p.get("prior_call_history", []), start=1):
            call_id = f"seed_{p['patient_id'].lower()}_{idx}"
            conn.execute(
                """
                INSERT OR IGNORE INTO calls (
                    call_id, line_id, direction, caller_role, verified_patient_id,
                    language, playback_speed, current_state, call_status,
                    adherence_status, missed_days, teach_back_status,
                    summary_note, started_at, ended_at
                ) VALUES (?, ?, 'outbound', 'patient', ?, ?, 0.9, 'S6_WRAP_UP_AND_LOG',
                          'completed', 'on_track', 0, 'first_try', ?, ?, ?)
                """,
                (
                    call_id,
                    p["line_id"],
                    p["patient_id"],
                    p.get("preferred_language", "hi-IN"),
                    hist.get("note", ""),
                    f"{hist.get('date', '2026-11-22')}T19:15:00+05:30",
                    f"{hist.get('date', '2026-11-22')}T19:18:00+05:30",
                ),
            )

    def create_patient_from_opd(self, payload: dict[str, Any]) -> dict[str, Any]:
        patient_id = payload.get("patient_id") or f"PT_OPD_{uuid.uuid4().hex[:6].upper()}"
        line_id = payload.get("line_id") or f"LINE_OPD_{uuid.uuid4().hex[:4].upper()}"
        record = {
            "patient_id": patient_id,
            "name": payload["name"],
            "aliases": payload.get("aliases") or [payload["name"].lower(), payload["name"].split()[0].lower()],
            "age": int(payload["age"]),
            "gender": payload.get("gender", "U"),
            "preferred_language": payload.get("preferred_language", "hi-IN"),
            "line_id": line_id,
            "shared_phone_owner": payload.get("shared_phone_owner", "Self"),
            "preferred_callback_window": payload.get("preferred_callback_window", "19:00-20:00 IST"),
            "conditions": payload.get("conditions", []),
            "next_opd_date_iso": payload.get("next_opd_date_iso", "2026-12-15"),
            "next_opd_date_display": payload.get("next_opd_date_display", "15 December"),
            "nearest_jan_aushadhi": payload.get("nearest_jan_aushadhi", "Civil Hospital Jan Aushadhi Kendra"),
            "source": "opd_upload",
            "medicines": payload.get("medicines", []),
            "latest_lab": payload.get("latest_lab"),
            "prior_call_history": [],
        }
        now = now_ist_iso()
        with self.transaction() as conn:
            self._insert_patient_record(conn, record, now)
        return self.get_patient_by_id(patient_id)  # type: ignore[return-value]

    def list_lines(self) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute(
                """
                SELECT line_id,
                       GROUP_CONCAT(name || ' (' || age || ')', ', ') AS callers,
                       COUNT(*) AS profile_count,
                       MAX(preferred_language) AS default_language,
                       MAX(shared_phone_owner) AS shared_owner
                FROM patients
                GROUP BY line_id
                ORDER BY MIN(patient_id)
                """
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def list_patients(self) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute("SELECT patient_id FROM patients ORDER BY created_at, patient_id").fetchall()
            ids = [r["patient_id"] for r in rows]
        finally:
            conn.close()
        return [p for pid in ids if (p := self.get_patient_by_id(pid)) is not None]

    def get_patient_by_id(self, patient_id: str) -> dict[str, Any] | None:
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM patients WHERE patient_id = ?", (patient_id,)).fetchone()
            if not row:
                return None
            p = dict(row)
            p["aliases"] = json.loads(p.pop("aliases_json"))
            p["conditions"] = json.loads(p.pop("conditions_json"))
            meds = conn.execute(
                "SELECT * FROM medicines WHERE patient_id = ? ORDER BY id", (patient_id,)
            ).fetchall()
            p["medicines"] = [
                {**dict(m), "fasting_hypoglycemia_risk": bool(m["fasting_hypoglycemia_risk"])}
                for m in meds
            ]
            lab = conn.execute(
                "SELECT * FROM lab_results WHERE patient_id = ? ORDER BY id DESC LIMIT 1", (patient_id,)
            ).fetchone()
            p["latest_lab"] = dict(lab) if lab else None
            return p
        finally:
            conn.close()

    def list_candidates_for_matching(self, line_id: str | None = None) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT patient_id, name, aliases_json, age, line_id, preferred_language FROM patients"
            ).fetchall()
            res = []
            for r in rows:
                item = dict(r)
                item["aliases"] = json.loads(item.pop("aliases_json"))
                item["same_line"] = (item["line_id"] == line_id) if line_id else False
                res.append(item)
            return res
        finally:
            conn.close()

    def create_call(
        self,
        line_id: str,
        direction: str = "outbound",
        language: str = "hi-IN",
        playback_speed: float = 0.9,
        call_id: str | None = None,
    ) -> dict[str, Any]:
        cid = call_id or f"call_{uuid.uuid4().hex[:10]}"
        now = now_ist_iso()
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO calls (
                    call_id, line_id, direction, caller_role, verified_patient_id,
                    language, playback_speed, current_state, call_status,
                    adherence_status, missed_days, teach_back_status, summary_note, started_at
                ) VALUES (?, ?, ?, 'unknown', NULL, ?, ?, 'S1_GREETING_LANG_LOCK', 'in_progress',
                          'unknown', 0, 'not_attempted', '', ?)
                """,
                (cid, line_id, direction, language, playback_speed, now),
            )
        return self.get_call(cid)  # type: ignore[return-value]

    def get_call(self, call_id: str) -> dict[str, Any] | None:
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM calls WHERE call_id = ?", (call_id,)).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()

    def update_call(self, call_id: str, **fields: Any) -> dict[str, Any] | None:
        if not fields:
            return self.get_call(call_id)
        allowed = {
            "caller_role", "verified_patient_id", "language", "playback_speed",
            "current_state", "call_status", "adherence_status", "missed_days",
            "teach_back_status", "summary_note", "ended_at",
        }
        updates = {k: v for k, v in fields.items() if k in allowed}
        if not updates:
            return self.get_call(call_id)
        cols = ", ".join(f"{k} = ?" for k in updates)
        vals = list(updates.values()) + [call_id]
        with self.transaction() as conn:
            conn.execute(f"UPDATE calls SET {cols} WHERE call_id = ?", vals)
        return self.get_call(call_id)

    def get_cached_turn(self, call_id: str, turn_id: str) -> dict[str, Any] | None:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT response_json FROM call_turns WHERE call_id = ? AND turn_id = ?",
                (call_id, turn_id),
            ).fetchone()
            return json.loads(row["response_json"]) if row else None
        finally:
            conn.close()

    def record_turn(
        self,
        *,
        call_id: str,
        turn_id: str,
        fsm_state_before: str,
        fsm_state_after: str,
        input_source: str,
        stt_provider: str,
        llm_provider: str,
        tts_provider: str,
        normalizer_tags: list[str],
        tool_calls: list[dict[str, Any]],
        safety_blocked: bool,
        safety_reason: str,
        latency_ms: dict[str, float],
        response_payload: dict[str, Any],
    ) -> bool:
        now = now_ist_iso()
        with self.transaction() as conn:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO call_turns (
                    call_id, turn_id, fsm_state_before, fsm_state_after, input_source,
                    stt_provider, llm_provider, tts_provider, normalizer_tags_json,
                    tool_calls_json, safety_blocked, safety_reason, latency_ms_json,
                    response_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    call_id, turn_id, fsm_state_before, fsm_state_after, input_source,
                    stt_provider, llm_provider, tts_provider, json.dumps(normalizer_tags),
                    json.dumps(tool_calls), 1 if safety_blocked else 0, safety_reason,
                    json.dumps(latency_ms), json.dumps(response_payload), now,
                ),
            )
            return cur.rowcount > 0

    def create_callback_request(
        self,
        *,
        call_id: str,
        line_id: str,
        requested_for_ist: str,
        caller_relation: str,
        note: str = "",
        patient_id: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        idem = idempotency_key or f"cb:{call_id}:{requested_for_ist}"
        req_id = f"cb_{uuid.uuid4().hex[:8]}"
        now = now_ist_iso()
        with self.transaction() as conn:
            existing = conn.execute(
                "SELECT * FROM callback_requests WHERE idempotency_key = ?", (idem,)
            ).fetchone()
            if existing:
                return {**dict(existing), "deduplicated": True}
            conn.execute(
                """
                INSERT INTO callback_requests (
                    request_id, call_id, line_id, patient_id, requested_for_ist,
                    caller_relation, note, status, idempotency_key, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'requested', ?, ?)
                """,
                (req_id, call_id, line_id, patient_id, requested_for_ist, caller_relation, note, idem, now),
            )
            row = conn.execute("SELECT * FROM callback_requests WHERE request_id = ?", (req_id,)).fetchone()
            return {**dict(row), "deduplicated": False}

    def create_nurse_ticket(
        self,
        *,
        call_id: str,
        line_id: str,
        reason: str,
        severity: str,
        clinical_tags: list[str],
        summary: str,
        patient_id: str | None = None,
    ) -> dict[str, Any]:
        """Episode-aware 24h deduplication; always admits Tier-0 or worsening episodes."""
        scope = patient_id or line_id
        dedup_key = f"{scope}:{reason}:{today_ist_date()}"
        now = now_ist_iso()
        is_worsening = any(t.endswith("_WORSENING") or t == "SYMPTOM_WORSENING" for t in clinical_tags)

        with self.transaction() as conn:
            existing = conn.execute(
                """
                SELECT * FROM nurse_tickets
                WHERE dedup_key = ? AND status IN ('queued', 'acknowledged')
                ORDER BY episode_seq DESC LIMIT 1
                """,
                (dedup_key,),
            ).fetchone()

            if existing and severity != "tier_0_emergency" and not is_worsening:
                merged_tags = sorted(set(json.loads(existing["clinical_tags_json"])) | set(clinical_tags))
                merged_summary = existing["summary"]
                if summary and summary not in merged_summary:
                    merged_summary = f"{merged_summary} | {summary}"
                conn.execute(
                    """
                    UPDATE nurse_tickets
                    SET clinical_tags_json = ?, summary = ?, updated_at = ?
                    WHERE ticket_id = ?
                    """,
                    (json.dumps(merged_tags), merged_summary, now, existing["ticket_id"]),
                )
                updated = conn.execute(
                    "SELECT * FROM nurse_tickets WHERE ticket_id = ?", (existing["ticket_id"],)
                ).fetchone()
                out = dict(updated)
                out["clinical_tags"] = json.loads(out.pop("clinical_tags_json"))
                out["deduplicated"] = True
                return out

            seq = (existing["episode_seq"] + 1) if existing else 1
            ticket_id = f"TKT_{uuid.uuid4().hex[:8].upper()}"
            conn.execute(
                """
                INSERT INTO nurse_tickets (
                    ticket_id, call_id, patient_id, line_id, reason, severity,
                    status, clinical_tags_json, summary, dedup_key, episode_seq,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'queued', ?, ?, ?, ?, ?, ?)
                """,
                (
                    ticket_id, call_id, patient_id, line_id, reason, severity,
                    json.dumps(clinical_tags), summary, dedup_key, seq, now, now,
                ),
            )
            created = conn.execute(
                "SELECT * FROM nurse_tickets WHERE ticket_id = ?", (ticket_id,)
            ).fetchone()
            out = dict(created)
            out["clinical_tags"] = json.loads(out.pop("clinical_tags_json"))
            out["deduplicated"] = False
            return out

    def update_ticket_status(self, ticket_id: str, status: str) -> dict[str, Any] | None:
        if status not in ("queued", "acknowledged", "resolved"):
            raise ValueError(f"Invalid ticket status: {status}")
        now = now_ist_iso()
        with self.transaction() as conn:
            conn.execute(
                "UPDATE nurse_tickets SET status = ?, updated_at = ? WHERE ticket_id = ?",
                (status, now, ticket_id),
            )
            row = conn.execute("SELECT * FROM nurse_tickets WHERE ticket_id = ?", (ticket_id,)).fetchone()
            if not row:
                return None
            out = dict(row)
            out["clinical_tags"] = json.loads(out.pop("clinical_tags_json"))
            return out

    def create_family_message(
        self, *, call_id: str, patient_id: str, recipient_label: str, preview_text: str
    ) -> dict[str, Any]:
        msg_id = f"sms_{uuid.uuid4().hex[:8]}"
        now = now_ist_iso()
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO family_messages (msg_id, call_id, patient_id, recipient_label, preview_text, status, created_at)
                VALUES (?, ?, ?, ?, ?, 'simulated_sent', ?)
                """,
                (msg_id, call_id, patient_id, recipient_label, preview_text, now),
            )
            row = conn.execute("SELECT * FROM family_messages WHERE msg_id = ?", (msg_id,)).fetchone()
            return dict(row)

    def get_longitudinal_brief(self, patient_id: str, line_id: str) -> str:
        """Builds a compact ~60-token memory summary only AFTER caller verification."""
        conn = self._connect()
        try:
            prev_calls = conn.execute(
                """
                SELECT call_status, adherence_status, teach_back_status, summary_note, started_at
                FROM calls
                WHERE verified_patient_id = ? AND call_status != 'in_progress'
                ORDER BY started_at DESC LIMIT 2
                """,
                (patient_id,),
            ).fetchall()
            open_tickets = conn.execute(
                """
                SELECT reason, severity, summary FROM nurse_tickets
                WHERE patient_id = ? AND status IN ('queued', 'acknowledged')
                ORDER BY created_at DESC LIMIT 2
                """,
                (patient_id,),
            ).fetchall()
            pending_cb = conn.execute(
                """
                SELECT requested_for_ist, caller_relation FROM callback_requests
                WHERE line_id = ? AND status = 'requested'
                ORDER BY created_at DESC LIMIT 1
                """,
                (line_id,),
            ).fetchone()

            parts: list[str] = []
            for c in prev_calls:
                date_part = c["started_at"][:10]
                note = c["summary_note"] or c["adherence_status"]
                parts.append(f"Prev call ({date_part}): {note} [teach-back={c['teach_back_status']}]")
            for t in open_tickets:
                parts.append(f"Open ticket ({t['severity']}): {t['reason']} - {t['summary'][:70]}")
            if pending_cb:
                parts.append(
                    f"Recent callback request by {pending_cb['caller_relation']} for {pending_cb['requested_for_ist']}"
                )
            return " | ".join(parts) if parts else "No prior call notes."
        finally:
            conn.close()

    def list_nurse_tickets(self) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute(
                """
                SELECT nt.*, p.name AS patient_name
                FROM nurse_tickets nt
                LEFT JOIN patients p ON nt.patient_id = p.patient_id
                ORDER BY CASE nt.severity WHEN 'tier_0_emergency' THEN 0 WHEN 'tier_1_nurse_24h' THEN 1 ELSE 2 END,
                         nt.created_at DESC
                """
            ).fetchall()
            res = []
            for r in rows:
                d = dict(r)
                d["clinical_tags"] = json.loads(d.pop("clinical_tags_json"))
                res.append(d)
            return res
        finally:
            conn.close()

    def list_callbacks(self) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM callback_requests ORDER BY created_at DESC LIMIT 50"
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def list_calls(self) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute(
                """
                SELECT c.*, p.name AS patient_name
                FROM calls c
                LEFT JOIN patients p ON c.verified_patient_id = p.patient_id
                ORDER BY c.started_at DESC LIMIT 50
                """
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def list_family_messages(self) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM family_messages ORDER BY created_at DESC LIMIT 30"
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()
