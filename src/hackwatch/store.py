"""SQLite state: what's installed, what's waiting for approval, what failed."""

from __future__ import annotations

import json
import secrets
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path

OPEN = ("ready", "blocked", "notify", "applying", "failed")

SCHEMA = """
create table if not exists installed (
    hack_id text primary key, versions text not null, filename text
);
create table if not exists pending (
    token text primary key, hack_id text not null, versions text not null,
    staged_path text, status text not null, notes text default '', page_url text default '',
    message text default '', created real not null, notified_at real
);
create table if not exists skipped (hack_id text, versions text, primary key (hack_id, versions));
create table if not exists check_failures (
    hack_id text, step_id text, since real, message text, primary key (hack_id, step_id)
);
"""


@dataclass(slots=True)
class Pending:
    token: str
    hack_id: str
    versions: dict[str, str]
    staged_path: str | None
    status: str
    notes: str
    page_url: str
    message: str
    created: float
    notified_at: float | None


def _key(versions: dict[str, str]) -> str:
    return json.dumps(versions, sort_keys=True)


class Store:
    def __init__(self, db_path: Path):
        db_path.parent.mkdir(parents=True, exist_ok=True)
        # one connection shared by the web threads and the check loop, serialized by a lock
        self._db = sqlite3.connect(db_path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self._db.executescript(SCHEMA)

    def _exec(self, sql: str, args: tuple = ()) -> sqlite3.Cursor:
        with self._lock:
            return self._db.execute(sql, args)

    def installed_versions(self, hack_id: str) -> dict[str, str]:
        row = self._exec("select versions from installed where hack_id=?", (hack_id,)).fetchone()
        return json.loads(row["versions"]) if row else {}

    def installed_file(self, hack_id: str) -> str | None:
        row = self._exec("select filename from installed where hack_id=?", (hack_id,)).fetchone()
        return row["filename"] if row else None

    def set_installed(self, hack_id: str, versions: dict[str, str], filename: str | None) -> None:
        self._exec(
            "insert into installed values (?,?,?) on conflict(hack_id) do update set "
            "versions=excluded.versions, filename=excluded.filename",
            (hack_id, _key(versions), filename),
        )

    def seed(self, hack_id: str, versions: dict[str, str], filename: str | None) -> None:
        self._exec(
            "insert or ignore into installed values (?,?,?)", (hack_id, _key(versions), filename)
        )

    def upsert_pending(
        self, hack_id: str, versions: dict[str, str], **fields
    ) -> tuple[Pending, bool]:
        key = _key(versions)
        marks = ",".join("?" * len(OPEN))
        with self._lock:
            row = self._db.execute(
                f"select * from pending where hack_id=? and versions=? and status in ({marks})",
                (hack_id, key, *OPEN),
            ).fetchone()
            if row:
                return self._row(row), False
            self._db.execute(
                f"update pending set status='superseded' where hack_id=? and status in ({marks}) "
                "and status != 'applying'",
                (hack_id, *OPEN),
            )
            token = secrets.token_urlsafe(16)
            self._db.execute(
                "insert into pending (token, hack_id, versions, staged_path, status, notes, "
                "page_url, message, created) values (?,?,?,?,?,?,?,?,?)",
                (
                    token,
                    hack_id,
                    key,
                    fields.get("staged_path"),
                    fields.get("status", "ready"),
                    fields.get("notes", ""),
                    fields.get("page_url", ""),
                    fields.get("message", ""),
                    time.time(),
                ),
            )
            row = self._db.execute("select * from pending where token=?", (token,)).fetchone()
        return self._row(row), True

    def find_open(self, hack_id: str, versions: dict[str, str]) -> Pending | None:
        marks = ",".join("?" * len(OPEN))
        row = self._exec(
            f"select * from pending where hack_id=? and versions=? and status in ({marks})",
            (hack_id, _key(versions), *OPEN),
        ).fetchone()
        return self._row(row) if row else None

    def get_pending(self, token: str) -> Pending | None:
        row = self._exec("select * from pending where token=?", (token,)).fetchone()
        return self._row(row) if row else None

    def open_pendings(self) -> list[Pending]:
        marks = ",".join("?" * len(OPEN))
        rows = self._exec(
            f"select * from pending where status in ({marks}) order by created", OPEN
        ).fetchall()
        return [self._row(r) for r in rows]

    def claim_for_apply(self, token: str) -> bool:
        cur = self._exec(
            "update pending set status='applying' where token=? and status='ready'", (token,)
        )
        return cur.rowcount == 1

    def set_status(self, token: str, status: str, message: str = "") -> None:
        self._exec("update pending set status=?, message=? where token=?", (status, message, token))

    def set_notes(self, token: str, notes: str) -> None:
        self._exec("update pending set notes=? where token=?", (notes, token))

    def set_staged(self, token: str, staged_path: str) -> None:
        self._exec(
            "update pending set staged_path=?, status='ready', message='' where token=?",
            (staged_path, token),
        )

    def mark_notified(self, token: str, when: float) -> None:
        self._exec("update pending set notified_at=? where token=?", (when, token))

    def skip(self, hack_id: str, versions: dict[str, str]) -> None:
        self._exec("insert or ignore into skipped values (?,?)", (hack_id, _key(versions)))

    def is_skipped(self, hack_id: str, versions: dict[str, str]) -> bool:
        row = self._exec(
            "select 1 from skipped where hack_id=? and versions=?", (hack_id, _key(versions))
        ).fetchone()
        return row is not None

    def record_failure(self, hack_id: str, step_id: str, message: str) -> bool:
        """True only for the first failure of a streak, so it's notified once."""
        cur = self._exec(
            "insert or ignore into check_failures values (?,?,?,?)",
            (hack_id, step_id, time.time(), message),
        )
        if cur.rowcount == 0:
            self._exec(
                "update check_failures set message=? where hack_id=? and step_id=?",
                (message, hack_id, step_id),
            )
        return cur.rowcount == 1

    def clear_failure(self, hack_id: str, step_id: str) -> None:
        self._exec("delete from check_failures where hack_id=? and step_id=?", (hack_id, step_id))

    def failures(self) -> list[sqlite3.Row]:
        return self._exec("select * from check_failures order by since").fetchall()

    @staticmethod
    def _row(row: sqlite3.Row) -> Pending:
        return Pending(
            token=row["token"],
            hack_id=row["hack_id"],
            versions=json.loads(row["versions"]),
            staged_path=row["staged_path"],
            status=row["status"],
            notes=row["notes"] or "",
            page_url=row["page_url"] or "",
            message=row["message"] or "",
            created=row["created"],
            notified_at=row["notified_at"],
        )
