"""Causes that plain code can settle, and the rules-only controller used as the comparison.

``certain`` covers what the records prove by themselves. ``guess`` is an honest attempt to do
the rest without a language model: look for the reference in mail, then for key words. Its words
come from the ``dev`` mail only.
"""

from __future__ import annotations

import re

from .findings import Finding
from .match import Case, Evidence
from .tools import rupees

KEYWORDS: dict[str, tuple[str, ...]] = {
    "omitted_by_bank": ("omitted", "left out", "supplementary", "missing from"),
    "bank_refund_error": ("in error", "by mistake", "incorrect", "reversed", "reversal"),
    "bank_refund": ("we refunded", "refund of", "processed manually", "manual refund"),
    "not_our_payment": ("another payment aggregator", "belongs to another", "another client"),
}


def certain(case: Case, ev: Evidence) -> Finding | None:
    if "settlement_duplicate" in case.kinds:
        return Finding(case.id, "duplicate_bank_row", case.id, reasoning="Listed more than once.")
    p = ev.payments.get(case.id)
    if "settlement_missing" in case.kinds and p and p["captured_at"]:
        if p["captured_at"] > ev.last_settled_capture:
            why = f"Captured {p['captured_at']}; the file ends at {ev.last_settled_capture}."
            return Finding(case.id, "timing_cutoff", case.id, reasoning=why)
    if p and "settlement_wrong_amount" in case.kinds:
        row = ev.rows_for(case.id)[0]
        if row.captured_amount != p["captured_amount"]:
            return Finding(case.id, "short_settled", case.id, reasoning="Captured amounts differ.")
    return None


def guess(case: Case, ev: Evidence) -> tuple[Finding, set[str]]:
    """The best plain-code answer, and the evidence ids it read."""
    p = ev.payments.get(case.id)
    if case.id in ev.statement:
        text = ev.statement[case.id]["narration"]
        if re.search(r"CHARGEBACK|DISPUTE", text):
            for q in ev.payments.values():
                if q["id"][-6:] in text or (q["acquirer_ref"] and q["acquirer_ref"][-6:] in text):
                    return Finding(case.id, "chargeback", q["id"], [case.id]), {case.id}
        return Finding(case.id, "unexplained"), {case.id}

    refs = {case.id, case.id[-6:]}
    refs |= {p["acquirer_ref"][-6:]} if p else {r.acquirer_ref[-6:] for r in ev.rows_for(case.id)}
    if p:
        refs.add(f"Rs {rupees(p['captured_amount'])}")
    allowed = {
        "settlement_missing": ("omitted_by_bank",),
        "settlement_wrong_amount": ("bank_refund_error", "bank_refund"),
        "settlement_unknown_payment": ("not_our_payment",),
    }
    causes = [c for k in case.kinds for c in allowed.get(k, ())]
    for m in ev.mail.values():
        text = f"{m['subject']} {m['body']}"
        if not any(r in text for r in refs):
            continue
        for cause in causes:
            if any(w in text.lower() for w in KEYWORDS[cause]):
                return Finding(case.id, cause, case.id, [m["id"]]), {m["id"]}

    link = _link(case, ev)
    if link:
        return Finding(case.id, "garbled_reference", link, reasoning="Same shop and amount."), set()
    return Finding(case.id, "unexplained"), set()


def _link(case: Case, ev: Evidence) -> str | None:
    """A stray bank row and a lost payment with the same shop and amount, if only one pair fits."""
    settled = {r.key for r in ev.rows}
    lost = [p for p in ev.payments.values() if p["captured_amount"] and p["id"] not in settled]
    stray = [r for r in ev.rows if r.key not in ev.payments]
    pairs = [
        (p["id"], r.key)
        for p in lost
        for r in stray
        if p["merchant_id"] == r.merchant_id and p["captured_amount"] == r.captured_amount
    ]
    fits = [pid for pid, key in pairs if case.id in (pid, key)]
    return fits[0] if len(fits) == 1 else None
