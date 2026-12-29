"""Read-only lookups for one case. Every result carries an id, and the toolbox remembers which
ids were really shown, so a finding cannot cite something nobody read."""

from __future__ import annotations

from typing import Any

from .match import Evidence

LIMIT = 8


def rupees(paise: int) -> str:
    return f"{paise // 100:,}.{paise % 100:02d}"


class Toolbox:
    def __init__(self, ev: Evidence) -> None:
        self.ev = ev
        self.seen: set[str] = set()

    def call(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        tools = {
            "get_payment": self.get_payment,
            "find_payments": self.find_payments,
            "find_bank_rows": self.find_bank_rows,
            "search_mail": self.search_mail,
            "search_statement": self.search_statement,
        }
        if name not in tools:
            return {"error": f"no tool called {name}"}
        try:
            return tools[name](**args)
        except TypeError as exc:
            return {"error": f"bad arguments: {exc}"}

    def _show(self, items: list[dict[str, Any]]) -> dict[str, Any]:
        self.seen.update(i["evidence_id"] for i in items[:LIMIT])
        return {"results": items[:LIMIT], "total_found": len(items)}

    def _payment(self, p: dict[str, Any]) -> dict[str, Any]:
        keep = ("merchant_id", "status", "captured_at", "acquirer_ref")
        return {
            "evidence_id": p["id"],
            **{k: p[k] for k in keep},
            "amount_rupees": rupees(p["amount"]),
            "captured_rupees": rupees(p["captured_amount"]),
            "refunded_rupees": rupees(p["refunded_amount"]),
            "in_bank_file": bool(self.ev.rows_for(p["id"])),
        }

    def get_payment(self, payment_id: str) -> dict[str, Any]:
        p = self.ev.payments.get(payment_id)
        return self._show([self._payment(p)] if p else [])

    def find_payments(
        self, reference_part: str = "", amount_rupees: str = "", missing_from_bank: bool = False
    ) -> dict[str, Any]:
        """Payments in our ledger, by any part of a reference and/or the exact captured amount."""
        if not reference_part and not amount_rupees:
            return {"error": "give reference_part or amount_rupees"}
        part, amount = reference_part.upper(), _norm(amount_rupees)
        settled = {r.key for r in self.ev.rows}
        hits = [
            self._payment(p)
            for p in self.ev.payments.values()
            if (not part or part in p["id"].upper() or part in (p["acquirer_ref"] or "").upper())
            and (not amount or _norm(rupees(p["captured_amount"])) == amount)
            and (not missing_from_bank or p["id"] not in settled)
        ]
        return self._show(hits)

    def find_bank_rows(self, reference_part: str = "", amount_rupees: str = "") -> dict[str, Any]:
        """Rows of the bank's settlement file, by any part of a reference and/or captured amount."""
        if not reference_part and not amount_rupees:
            return {"error": "give reference_part or amount_rupees"}
        part, amount = reference_part.upper(), _norm(amount_rupees)
        hits = [
            {
                "evidence_id": f"ROW-{r.line}",
                "payment_id": r.key,
                "acquirer_ref": r.acquirer_ref,
                "merchant_id": r.merchant_id,
                "state": r.state,
                "captured_rupees": rupees(r.captured_amount or 0),
                "refunded_rupees": rupees(r.refunded_amount or 0),
                "known_to_us": r.key in self.ev.payments,
            }
            for r in self.ev.rows
            if (not part or part in r.key.upper() or part in r.acquirer_ref.upper())
            and (not amount or _norm(rupees(r.captured_amount or 0)) == amount)
        ]
        return self._show(hits)

    def search_mail(self, text: str) -> dict[str, Any]:
        """Mail from the bank that contains this exact text (any case)."""
        needle = text.strip().lower()
        if len(needle) < 3:
            return {"error": "search for at least 3 characters"}
        return self._show(
            [
                {"evidence_id": m["id"], "subject": m["subject"], "body": m["body"]}
                for m in self.ev.mail.values()
                if needle in f"{m['subject']} {m['body']}".lower()
            ]
        )

    def search_statement(self, text: str) -> dict[str, Any]:
        """Debits on our bank statement whose description contains this exact text."""
        needle = text.strip().lower()
        if len(needle) < 3:
            return {"error": "search for at least 3 characters"}
        return self._show(
            [
                {
                    "evidence_id": s["id"],
                    "description": s["narration"],
                    "amount_rupees": rupees(s["amount"]),
                }
                for s in self.ev.statement.values()
                if s["direction"] == "debit" and needle in s["narration"].lower()
            ]
        )


def _norm(amount: str) -> str:
    text = str(amount).replace(",", "").replace("Rs", "").replace("₹", "").strip()
    if not text:
        return ""
    whole, _, frac = text.partition(".")
    return f"{whole}.{(frac + '00')[:2]}"


_STR = {"type": "STRING"}
DECLARATIONS: list[dict[str, Any]] = [
    {
        "name": "get_payment",
        "description": "Read one payment from our ledger by its full id.",
        "parameters": {"type": "OBJECT", "properties": {"payment_id": _STR}, "required": ["payment_id"]},
    },
    {
        "name": "find_payments",
        "description": "Find payments in our ledger by part of a payment id or acquirer reference, "
        "and/or by exact captured amount in rupees, e.g. 1249.50.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "reference_part": _STR,
                "amount_rupees": _STR,
                "missing_from_bank": {"type": "BOOLEAN"},
            },
        },
    },
    {
        "name": "find_bank_rows",
        "description": "Find rows in the bank's settlement file by part of a reference and/or by "
        "exact captured amount in rupees.",
        "parameters": {
            "type": "OBJECT",
            "properties": {"reference_part": _STR, "amount_rupees": _STR},
        },
    },
    {
        "name": "search_mail",
        "description": "Search the bank's mail for an exact piece of text. The bank usually names "
        "a payment by the last 6 characters of our payment id or of the acquirer reference, or "
        "by its amount (written like 1,249.50) and capture time.",
        "parameters": {"type": "OBJECT", "properties": {"text": _STR}, "required": ["text"]},
    },
    {
        "name": "search_statement",
        "description": "Search the debits on our bank statement for an exact piece of text.",
        "parameters": {"type": "OBJECT", "properties": {"text": _STR}, "required": ["text"]},
    },
]
