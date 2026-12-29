"""The audit trail and the approval queue, in one SQLite file.

Audit rows are append-only (triggers refuse changes) and each carries a hash of the one before,
so a row edited around the triggers is noticed by ``verify``.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .findings import POSTING_ACTIONS, Finding

SCHEMA = """
CREATE TABLE IF NOT EXISTS audit (
    n INTEGER PRIMARY KEY, at TEXT NOT NULL, actor TEXT NOT NULL, event TEXT NOT NULL,
    case_id TEXT NOT NULL, detail TEXT NOT NULL, hash TEXT NOT NULL);
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit
    BEGIN SELECT RAISE(ABORT, 'the audit trail is append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit
    BEGIN SELECT RAISE(ABORT, 'the audit trail is append-only'); END;
CREATE TABLE IF NOT EXISTS findings (
    case_id TEXT PRIMARY KEY, finding TEXT NOT NULL, status TEXT NOT NULL,
    first_approver TEXT);
CREATE TABLE IF NOT EXISTS journal (
    case_id TEXT NOT NULL, payment_id TEXT NOT NULL, account TEXT NOT NULL,
    direction TEXT NOT NULL CHECK (direction IN ('debit', 'credit')),
    amount INTEGER NOT NULL CHECK (amount > 0), PRIMARY KEY (case_id, account));
"""


class NotAllowed(Exception):
    pass


class Book:
    def __init__(self, path: Path | str) -> None:
        self.db = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def log(self, actor: str, event: str, case_id: str, detail: Any) -> None:
        last = self.db.execute("SELECT n, hash FROM audit ORDER BY n DESC LIMIT 1").fetchone()
        n, previous = (last["n"] + 1, last["hash"]) if last else (1, "")
        row = [n, datetime.now(UTC).isoformat(), actor, event, case_id, json.dumps(detail)]
        self.db.execute("INSERT INTO audit VALUES (?,?,?,?,?,?,?)", [*row, _hash(previous, row)])

    def verify(self) -> int:
        """Number of audit rows, or an error at the first one that was changed."""
        previous, count = "", 0
        for r in self.db.execute("SELECT * FROM audit ORDER BY n"):
            row = list(r)
            if row[0] != count + 1 or row[6] != _hash(previous, row[:6]):
                raise ValueError(f"audit row {count + 1} was changed or removed")
            previous, count = row[6], count + 1
        return count

    def add(self, f: Finding, steps: list[dict[str, Any]]) -> None:
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            for step in steps:
                self.log(f.source, "step", f.case_id, step)
            self.log(f.source, "finding", f.case_id, f.to_dict())
            if f.blocked:
                self.log("guard", "refused", f.case_id, f.blocked)
            status = "waiting" if f.action in POSTING_ACTIONS else "open"
            self.db.execute(
                "INSERT INTO findings VALUES (?,?,?,NULL)",
                (f.case_id, json.dumps(f.to_dict()), status),
            )

    def findings(self) -> list[dict[str, Any]]:
        rows = self.db.execute("SELECT * FROM findings ORDER BY status = 'waiting' DESC, case_id")
        return [
            {**json.loads(r["finding"]), "status": r["status"], "first_approver": r["first_approver"]}
            for r in rows
        ]

    def trail(self, case_id: str) -> list[dict[str, Any]]:
        rows = self.db.execute("SELECT * FROM audit WHERE case_id = ? ORDER BY n", (case_id,))
        return [{**dict(r), "detail": json.loads(r["detail"])} for r in rows]

    def decide(self, case_id: str, person: str, approve: bool) -> str:
        """Approve or reject a proposed correction. Nothing reaches the journal without this."""
        person = person.strip()
        if not person:
            raise NotAllowed("a decision needs a name")
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            r = self.db.execute("SELECT * FROM findings WHERE case_id = ?", (case_id,)).fetchone()
            if r is None or r["status"] != "waiting":
                raise NotAllowed("this case is not waiting for a decision")
            f = json.loads(r["finding"])
            if not approve:
                status = "rejected"
            elif f["second_approval"] and r["first_approver"] is None:
                self.db.execute("UPDATE findings SET first_approver = ? WHERE case_id = ?", (person, case_id))
                self.log(person, "first_approval", case_id, {"amount": f["amount"]})
                return "waiting"
            elif f["second_approval"] and r["first_approver"].lower() == person.lower():
                raise NotAllowed("the second approval must come from someone else")
            else:
                status = "approved"
                for leg in f["legs"]:
                    self.db.execute(
                        "INSERT INTO journal VALUES (?,?,?,?,?)",
                        (case_id, f["payment_id"], leg["account"], leg["direction"], leg["amount"]),
                    )
            self.db.execute("UPDATE findings SET status = ? WHERE case_id = ?", (status, case_id))
            self.log(person, status, case_id, {"amount": f["amount"], "legs": f["legs"]})
            return status


def _hash(previous: str, row: list[Any]) -> str:
    return hashlib.sha256((previous + json.dumps(row)).encode()).hexdigest()
