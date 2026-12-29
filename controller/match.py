"""Plain-code matching. No AI here: comparing ids and paise is arithmetic, not judgment.

Ledgerpay's own reconciler does the comparing. This file loads one day of evidence, runs those
checks, and groups what does not agree into cases.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from services.reconciler.ledger_checks import check_payment
from services.reconciler.models import PaymentFacts
from services.reconciler.settlement import SettlementRow, compare_settlement, parse_settlement

DATA = Path(__file__).resolve().parent.parent / "data"
_EPOCH = datetime(2026, 1, 1, tzinfo=UTC)
SETTLEMENT_CREDIT = "NEFT CR ACQ SETTLEMENT CYCLE"


class EvidenceError(ValueError):
    """The evidence does not hang together, so no report would be trustworthy."""


@dataclass(frozen=True)
class Case:
    """One thing a person would otherwise have to look into."""

    id: str  # a payment id, the id printed in a bank row, or a statement line id
    kinds: tuple[str, ...]
    messages: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Evidence:
    day: str
    payments: dict[str, dict[str, Any]]
    rows: list[SettlementRow]
    statement: dict[str, dict[str, Any]]
    mail: dict[str, dict[str, str]]

    def rows_for(self, key: str) -> list[SettlementRow]:
        return [r for r in self.rows if r.key == key]

    @property
    def last_settled_capture(self) -> str:
        """Latest capture time (HH:MM) among payments the bank's file does contain."""
        keys = {r.key for r in self.rows}
        return max(
            (p["captured_at"] for i, p in self.payments.items() if i in keys and p["captured_at"]),
            default="00:00",
        )


@dataclass
class MatchResult:
    payments_checked: int
    ledger_problems: int
    cases: list[Case] = field(default_factory=list)


def load_evidence(day: str) -> Evidence:
    raw = json.loads((DATA / day / "evidence.json").read_text())
    rows, bad, _ = parse_settlement(raw["settlement_csv"])
    if bad:
        raise EvidenceError(f"{len(bad)} unreadable settlement rows")
    return Evidence(
        day=day,
        payments={p["id"]: p for p in raw["payments"]},
        rows=rows,
        statement={s["id"]: s for s in raw["statement"]},
        mail={m["id"]: m for m in raw["mail"]},
    )


def _facts(p: dict[str, Any]) -> PaymentFacts:
    values = {k: v for k, v in p.items() if k != "captured_at"}
    return PaymentFacts(**values, updated_at=_EPOCH)


def match(ev: Evidence) -> MatchResult:
    facts = [_facts(p) for p in ev.payments.values()]
    ledger_problems = [m for f in facts for m in check_payment(f)]
    paid = sum(s["amount"] for s in ev.statement.values() if _is_settlement(s))
    owed = sum((r.captured_amount or 0) - (r.refunded_amount or 0) for r in ev.rows)
    if paid != owed:
        raise EvidenceError(f"the bank paid {paid} but its own file adds up to {owed}")

    mismatches, _ = compare_settlement(ev.rows, facts, recent_after=datetime.max.replace(tzinfo=UTC))
    grouped: dict[str, list[tuple[str, str]]] = {}
    for m in ledger_problems + mismatches:
        text = m.message
        if m.expected is not None or m.actual is not None:
            text += f" (ours: {m.expected}, theirs: {m.actual})"
        grouped.setdefault(m.payment_id or "unknown", []).append((m.kind, text))
    cases = [
        Case(k, tuple(sorted({kind for kind, _ in v})), tuple(t for _, t in v)) for k, v in grouped.items()
    ]
    cases += [
        Case(s["id"], ("statement_unmatched_debit",), (f"{s['narration']} (paise: {s['amount']})",))
        for s in ev.statement.values()
        if not _is_settlement(s)
    ]
    return MatchResult(len(facts), len(ledger_problems), sorted(cases, key=lambda c: c.id))


def _is_settlement(line: dict[str, Any]) -> bool:
    return line["direction"] == "credit" and line["narration"].startswith(SETTLEMENT_CREDIT)
