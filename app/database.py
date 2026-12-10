"""SQLite (WAL mode) persistence layer for Swim Backup Timer."""

from __future__ import annotations

import sqlite3
import uuid
from contextlib import contextmanager
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from app.config import DATABASE_PATH, DEFAULT_LANES
from app.time_utils import infer_distance_m, supports_100m_split

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS meet_info (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    name TEXT NOT NULL DEFAULT 'Swim Meet',
    meet_date TEXT NOT NULL DEFAULT '',
    venue TEXT NOT NULL DEFAULT '',
    default_lanes INTEGER NOT NULL DEFAULT 8 CHECK (default_lanes BETWEEN 1 AND 12),
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_number INTEGER NOT NULL UNIQUE,
    event_name TEXT NOT NULL,
    heats INTEGER NOT NULL DEFAULT 1 CHECK (heats >= 1),
    lanes INTEGER CHECK (lanes IS NULL OR (lanes BETWEEN 1 AND 12)),
    distance_m INTEGER CHECK (distance_m IS NULL OR distance_m >= 25),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS backup_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id TEXT NOT NULL,
    event_number INTEGER NOT NULL,
    event_name TEXT NOT NULL,
    heat_number INTEGER NOT NULL CHECK (heat_number >= 1),
    lane_number INTEGER NOT NULL CHECK (lane_number BETWEEN 1 AND 12),
    require_100m_split INTEGER NOT NULL DEFAULT 0 CHECK (require_100m_split IN (0, 1)),
    notes TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'captured', 'cancelled')),
    result_code TEXT CHECK (result_code IS NULL OR result_code IN ('OK', 'DNS', 'DNF', 'NT')),
    final_time_display TEXT,
    final_time_cs INTEGER,
    split_100m_display TEXT,
    split_100m_cs INTEGER,
    captured_by TEXT NOT NULL DEFAULT '',
    requested_at TEXT NOT NULL,
    captured_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_requests_status_time
    ON backup_requests (status, requested_at DESC);

CREATE INDEX IF NOT EXISTS idx_requests_event_heat_lane
    ON backup_requests (event_number, heat_number, lane_number);

CREATE INDEX IF NOT EXISTS idx_requests_lane_status
    ON backup_requests (lane_number, status);
"""


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def today_iso() -> str:
    """Return current local date in YYYY-MM-DD format."""
    return date.today().isoformat()


class Database:
    """Lightweight SQLite WAL database wrapper."""

    def __init__(self, db_path: Path | str = DATABASE_PATH) -> None:
        self.db_path = Path(db_path)

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(
            str(self.db_path),
            timeout=10.0,
            check_same_thread=False,
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA busy_timeout=5000;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        conn = self._connect()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init_db(self) -> str:
        """Create schema if missing and verify WAL mode is active."""
        with self.connection() as conn:
            journal_mode = conn.execute("PRAGMA journal_mode=WAL;").fetchone()[0]
            conn.executescript(SCHEMA_SQL)
            existing = conn.execute("SELECT id, meet_date FROM meet_info WHERE id = 1").fetchone()
            if existing is None:
                conn.execute(
                    """
                    INSERT INTO meet_info (id, name, meet_date, venue, default_lanes, updated_at)
                    VALUES (1, ?, ?, '', ?, ?)
                    """,
                    ("Swim Meet", today_iso(), DEFAULT_LANES, utc_now_iso()),
                )
            elif not (existing["meet_date"] or "").strip():
                conn.execute(
                    """
                    UPDATE meet_info
                    SET meet_date = ?, updated_at = ?
                    WHERE id = 1
                    """,
                    (today_iso(), utc_now_iso()),
                )
        return str(journal_mode).lower()

    def get_journal_mode(self) -> str:
        with self.connection() as conn:
            row = conn.execute("PRAGMA journal_mode;").fetchone()
            return str(row[0]).lower() if row else "unknown"

    # ------------------------------------------------------------------
    # Meet Info & Events
    # ------------------------------------------------------------------

    def get_meet_info(self) -> dict[str, Any]:
        with self.connection() as conn:
            row = conn.execute("SELECT * FROM meet_info WHERE id = 1").fetchone()
            if row is None:
                return {
                    "id": 1,
                    "name": "Swim Meet",
                    "meet_date": today_iso(),
                    "venue": "",
                    "default_lanes": DEFAULT_LANES,
                    "updated_at": utc_now_iso(),
                }
            return dict(row)

    def update_meet_info(
        self,
        name: str,
        meet_date: str = "",
        venue: str = "",
        default_lanes: int = DEFAULT_LANES,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        with self.connection() as conn:
            conn.execute(
                """
                INSERT INTO meet_info (id, name, meet_date, venue, default_lanes, updated_at)
                VALUES (1, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name = excluded.name,
                    meet_date = excluded.meet_date,
                    venue = excluded.venue,
                    default_lanes = excluded.default_lanes,
                    updated_at = excluded.updated_at
                """,
                (name.strip(), meet_date.strip(), venue.strip(), int(default_lanes), now),
            )
            row = conn.execute("SELECT * FROM meet_info WHERE id = 1").fetchone()
            return dict(row)

    def list_events(self) -> list[dict[str, Any]]:
        with self.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM events ORDER BY event_number ASC"
            ).fetchall()
            return [dict(r) for r in rows]

    def get_event_by_number(self, event_number: int) -> dict[str, Any] | None:
        with self.connection() as conn:
            row = conn.execute(
                "SELECT * FROM events WHERE event_number = ?",
                (int(event_number),),
            ).fetchone()
            return dict(row) if row else None

    def upsert_event(
        self,
        event_number: int,
        event_name: str,
        heats: int = 1,
        lanes: int | None = None,
        distance_m: int | None = None,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        resolved_distance = (
            int(distance_m) if distance_m is not None else infer_distance_m(event_name)
        )
        with self.connection() as conn:
            conn.execute(
                """
                INSERT INTO events (event_number, event_name, heats, lanes, distance_m, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(event_number) DO UPDATE SET
                    event_name = excluded.event_name,
                    heats = excluded.heats,
                    lanes = excluded.lanes,
                    distance_m = excluded.distance_m
                """,
                (
                    int(event_number),
                    event_name.strip(),
                    max(1, int(heats)),
                    int(lanes) if lanes is not None else None,
                    resolved_distance,
                    now,
                ),
            )
            row = conn.execute(
                "SELECT * FROM events WHERE event_number = ?",
                (int(event_number),),
            ).fetchone()
            return dict(row)

    def delete_event(self, event_number: int) -> bool:
        with self.connection() as conn:
            cur = conn.execute(
                "DELETE FROM events WHERE event_number = ?",
                (int(event_number),),
            )
            return cur.rowcount > 0

    def import_meet_data(
        self,
        events: list[dict[str, Any]],
        meet_name: str | None = None,
        meet_date: str | None = None,
        venue: str | None = None,
        default_lanes: int | None = None,
        replace_existing: bool = True,
    ) -> dict[str, Any]:
        """Atomically import meet metadata and events into SQLite."""
        now = utc_now_iso()
        with self.connection() as conn:
            current_meet = conn.execute("SELECT * FROM meet_info WHERE id = 1").fetchone()
            final_name = (
                meet_name.strip()
                if meet_name and meet_name.strip()
                else (current_meet["name"] if current_meet else "Swim Meet")
            )
            final_date = (
                meet_date.strip()
                if meet_date is not None
                else (current_meet["meet_date"] if current_meet else "")
            )
            final_venue = (
                venue.strip()
                if venue is not None
                else (current_meet["venue"] if current_meet else "")
            )
            final_lanes = (
                int(default_lanes)
                if default_lanes is not None
                else (current_meet["default_lanes"] if current_meet else DEFAULT_LANES)
            )
            final_lanes = max(1, min(12, final_lanes))

            conn.execute(
                """
                INSERT INTO meet_info (id, name, meet_date, venue, default_lanes, updated_at)
                VALUES (1, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name = excluded.name,
                    meet_date = excluded.meet_date,
                    venue = excluded.venue,
                    default_lanes = excluded.default_lanes,
                    updated_at = excluded.updated_at
                """,
                (final_name, final_date, final_venue, final_lanes, now),
            )

            if replace_existing:
                conn.execute("DELETE FROM events")

            imported_count = 0
            for ev in events:
                conn.execute(
                    """
                    INSERT INTO events (event_number, event_name, heats, lanes, distance_m, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(event_number) DO UPDATE SET
                        event_name = excluded.event_name,
                        heats = excluded.heats,
                        lanes = excluded.lanes,
                        distance_m = excluded.distance_m
                    """,
                    (
                        int(ev["event_number"]),
                        str(ev["event_name"]).strip(),
                        max(1, int(ev.get("heats") or 1)),
                        int(ev["lanes"]) if ev.get("lanes") is not None else None,
                        int(ev["distance_m"]) if ev.get("distance_m") is not None else None,
                        now,
                    ),
                )
                imported_count += 1

            meet_row = dict(conn.execute("SELECT * FROM meet_info WHERE id = 1").fetchone())
            total_events = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]

        return {
            "meet": meet_row,
            "imported_events": imported_count,
            "total_events": total_events,
        }

    # ------------------------------------------------------------------
    # Backup Time Requests
    # ------------------------------------------------------------------

    def create_backup_requests(
        self,
        event_number: int,
        heat_number: int,
        lanes: list[int],
        split_100m_lanes: list[int] | None = None,
        event_name: str | None = None,
        notes: str = "",
        is_custom_event: bool = False,
    ) -> list[dict[str, Any]]:
        """Create one backup request row per selected lane in a single transaction."""
        split_set = set(split_100m_lanes or [])
        batch_id = uuid.uuid4().hex[:12]
        now = utc_now_iso()
        created: list[dict[str, Any]] = []

        with self.connection() as conn:
            ev_row = (
                None
                if is_custom_event
                else conn.execute(
                    "SELECT event_name, distance_m FROM events WHERE event_number = ?",
                    (int(event_number),),
                ).fetchone()
            )

            resolved_name = (event_name or "").strip()
            if not resolved_name:
                resolved_name = ev_row["event_name"] if ev_row else f"Event {event_number}"

            resolved_distance = ev_row["distance_m"] if ev_row else None
            is_listed_event = (ev_row is not None) and (not is_custom_event)
            if (
                split_set
                and is_listed_event
                and not supports_100m_split(resolved_distance, resolved_name)
            ):
                raise ValueError(
                    "100m split times are only available for events of 200m or more."
                )

            for lane in sorted(set(lanes)):
                req_split = 1 if lane in split_set else 0
                cur = conn.execute(
                    """
                    INSERT INTO backup_requests (
                        batch_id, event_number, event_name, heat_number,
                        lane_number, require_100m_split, notes, status, requested_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?)
                    """,
                    (
                        batch_id,
                        int(event_number),
                        resolved_name,
                        int(heat_number),
                        int(lane),
                        req_split,
                        notes.strip(),
                        now,
                    ),
                )
                row = conn.execute(
                    "SELECT * FROM backup_requests WHERE id = ?",
                    (cur.lastrowid,),
                ).fetchone()
                created.append(dict(row))

        return created

    def list_requests(
        self,
        status: str | None = None,
        lane: int | None = None,
        event_number: int | None = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []

        if status and status != "all":
            clauses.append("status = ?")
            params.append(status)
        if lane is not None:
            clauses.append("lane_number = ?")
            params.append(int(lane))
        if event_number is not None:
            clauses.append("event_number = ?")
            params.append(int(event_number))

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        # Pending items ordered newest batch first, then ascending lane for readability
        order_sql = (
            "ORDER BY CASE status WHEN 'pending' THEN 0 WHEN 'captured' THEN 1 ELSE 2 END, "
            "requested_at DESC, event_number ASC, heat_number ASC, lane_number ASC"
        )
        params.append(max(1, min(1000, int(limit))))

        with self.connection() as conn:
            rows = conn.execute(
                f"SELECT * FROM backup_requests {where_sql} {order_sql} LIMIT ?",
                params,
            ).fetchall()
            return [dict(r) for r in rows]

    def get_request(self, request_id: int) -> dict[str, Any] | None:
        with self.connection() as conn:
            row = conn.execute(
                "SELECT * FROM backup_requests WHERE id = ?",
                (int(request_id),),
            ).fetchone()
            return dict(row) if row else None

    def capture_time(
        self,
        request_id: int,
        result_code: str,
        final_time_display: str | None,
        final_time_cs: int | None,
        split_100m_display: str | None = None,
        split_100m_cs: int | None = None,
        captured_by: str = "",
    ) -> dict[str, Any] | None:
        now = utc_now_iso()
        with self.connection() as conn:
            cur = conn.execute(
                """
                UPDATE backup_requests
                SET status = 'captured',
                    result_code = ?,
                    final_time_display = ?,
                    final_time_cs = ?,
                    split_100m_display = ?,
                    split_100m_cs = ?,
                    captured_by = ?,
                    captured_at = ?
                WHERE id = ?
                """,
                (
                    result_code,
                    final_time_display,
                    final_time_cs,
                    split_100m_display,
                    split_100m_cs,
                    captured_by.strip(),
                    now,
                    int(request_id),
                ),
            )
            if cur.rowcount == 0:
                return None
            row = conn.execute(
                "SELECT * FROM backup_requests WHERE id = ?",
                (int(request_id),),
            ).fetchone()
            return dict(row)

    def reopen_request(self, request_id: int) -> dict[str, Any] | None:
        with self.connection() as conn:
            cur = conn.execute(
                """
                UPDATE backup_requests
                SET status = 'pending',
                    captured_at = NULL
                WHERE id = ?
                """,
                (int(request_id),),
            )
            if cur.rowcount == 0:
                return None
            row = conn.execute(
                "SELECT * FROM backup_requests WHERE id = ?",
                (int(request_id),),
            ).fetchone()
            return dict(row)

    def delete_request(self, request_id: int) -> bool:
        with self.connection() as conn:
            cur = conn.execute(
                "DELETE FROM backup_requests WHERE id = ?",
                (int(request_id),),
            )
            return cur.rowcount > 0

    def clear_requests(self, status: str | None = None) -> int:
        with self.connection() as conn:
            if status and status != "all":
                cur = conn.execute(
                    "DELETE FROM backup_requests WHERE status = ?",
                    (status,),
                )
            else:
                cur = conn.execute("DELETE FROM backup_requests")
            return cur.rowcount

    def get_counts(self) -> dict[str, int]:
        with self.connection() as conn:
            rows = conn.execute(
                "SELECT status, COUNT(*) AS cnt FROM backup_requests GROUP BY status"
            ).fetchall()
            counts = {"pending": 0, "captured": 0, "cancelled": 0, "total": 0}
            for row in rows:
                counts[row["status"]] = row["cnt"]
                counts["total"] += row["cnt"]
            return counts


db = Database()
