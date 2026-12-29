"""Plain-code checks on every finding, whoever made it, before a person sees it.

A finding that fails becomes ``unexplained`` with the reason kept. The amount and the ledger
legs are worked out here from the records, with Ledgerpay's own posting rules.
"""

from __future__ import annotations

from dataclasses import replace

from libs.ledger.posting import Leg, assert_balanced, refund_legs

from .findings import CAUSES, Finding
from .match import Case, Evidence
from .tools import rupees

SECOND_APPROVAL_PAISE = 10_000_00  # Rs 10,000 and above needs two people
NEEDS_MAIL = {"omitted_by_bank", "bank_refund", "bank_refund_error", "not_our_payment"}


class Refused(Exception):
    pass


class Guard:
    """One per run: it remembers what was already posted, so nothing is corrected twice."""

    def __init__(self, ev: Evidence) -> None:
        self.ev = ev
        self.corrected: set[str] = set()

    def check(self, case: Case, f: Finding, seen: set[str]) -> Finding:
        try:
            return self._check(case, f, seen)
        except Refused as why:
            return replace(
                f, cause="unexplained", proposed_cause=f.cause, blocked=str(why), legs=[], amount=None
            )

    def _check(self, case: Case, f: Finding, seen: set[str]) -> Finding:
        if f.cause not in CAUSES:
            raise Refused(f"unknown cause {f.cause!r}")
        if f.cause == "unexplained":
            return f
        unread = sorted(set(f.evidence_ids) - seen - {case.id})
        if unread:
            raise Refused(f"cites evidence that was never read: {', '.join(unread)}")
        if f.cause in NEEDS_MAIL:
            self._mail_names_it(case, f)
        return getattr(self, f"_{f.cause}")(case, f)

    # --- shared checks ---------------------------------------------------------------------

    def _mail_names_it(self, case: Case, f: Finding) -> None:
        """At least one cited mail must point at this very payment, by reference or by amount."""
        names = {case.id, case.id[-6:]}
        p = self.ev.payments.get(case.id)
        if p:
            names |= {p["acquirer_ref"][-6:], rupees(p["captured_amount"])}
        for row in self.ev.rows_for(case.id):
            names |= {row.acquirer_ref[-6:], rupees(row.captured_amount or 0)}
        cited = [self.ev.mail[i] for i in f.evidence_ids if i in self.ev.mail]
        if not any(n in f"{m['subject']} {m['body']}" for m in cited for n in names):
            raise Refused("no cited mail names this payment")

    def _own(self, case: Case, *, in_file: bool) -> dict:
        p = self.ev.payments.get(case.id)
        if p is None:
            raise Refused("this case is not one of our payments")
        if bool(self.ev.rows_for(case.id)) != in_file:
            raise Refused("the bank's file " + ("does not have" if in_file else "has") + " this payment")
        return p

    # --- one check per cause ---------------------------------------------------------------

    def _timing_cutoff(self, case: Case, f: Finding) -> Finding:
        p = self._own(case, in_file=False)
        if (p["captured_at"] or "") <= self.ev.last_settled_capture:
            raise Refused("payments captured later than this one are in the bank's file")
        return replace(f, payment_id=case.id)

    def _omitted_by_bank(self, case: Case, f: Finding) -> Finding:
        self._own(case, in_file=False)
        return replace(f, payment_id=case.id)

    def _duplicate_bank_row(self, case: Case, f: Finding) -> Finding:
        self._own(case, in_file=True)
        if len(self.ev.rows_for(case.id)) < 2:
            raise Refused("the bank's file lists this payment once")
        return replace(f, payment_id=case.id)

    def _short_settled(self, case: Case, f: Finding) -> Finding:
        p = self._own(case, in_file=True)
        if self.ev.rows_for(case.id)[0].captured_amount == p["captured_amount"]:
            raise Refused("the captured amounts agree")
        return replace(f, payment_id=case.id)

    def _refund_gap(self, case: Case) -> tuple[dict, int]:
        p = self._own(case, in_file=True)
        gap = (self.ev.rows_for(case.id)[0].refunded_amount or 0) - p["refunded_amount"]
        if gap <= 0:
            raise Refused("the bank does not show a larger refund than we do")
        return p, gap

    def _bank_refund(self, case: Case, f: Finding) -> Finding:
        p, gap = self._refund_gap(case)
        return self._post(f, p, gap, refund=True, key=case.id)

    def _bank_refund_error(self, case: Case, f: Finding) -> Finding:
        self._refund_gap(case)
        return replace(f, payment_id=case.id)

    def _not_our_payment(self, case: Case, f: Finding) -> Finding:
        if case.id in self.ev.payments or not self.ev.rows_for(case.id):
            raise Refused("this is not an unknown row in the bank's file")
        return replace(f, payment_id=None)

    def _garbled_reference(self, case: Case, f: Finding) -> Finding:
        """The link must be the only one possible: one lost payment, one stray row, same facts."""
        p = self.ev.payments.get(f.payment_id or "")
        if p is None or self.ev.rows_for(p["id"]):
            raise Refused("the linked payment is not one of ours that is missing from the file")
        same = [
            r
            for r in self.ev.rows
            if r.key not in self.ev.payments
            and r.captured_amount == p["captured_amount"]
            and r.merchant_id == p["merchant_id"]
            and r.refunded_amount == p["refunded_amount"]
        ]
        if len(same) != 1:
            raise Refused(f"{len(same)} stray bank rows fit this payment, not exactly one")
        if case.id not in (p["id"], same[0].key):
            raise Refused("the link does not involve this case")
        return f

    def _chargeback(self, case: Case, f: Finding) -> Finding:
        line = self.ev.statement.get(case.id)
        p = self.ev.payments.get(f.payment_id or "")
        if line is None or line["direction"] != "debit":
            raise Refused("a chargeback needs a debit on our bank statement")
        if p is None:
            raise Refused("the payment does not exist")
        text = line["narration"]
        if p["id"][-6:] not in text and p["acquirer_ref"][-6:] not in text:
            raise Refused("the bank's description does not name this payment")
        return self._post(f, p, line["amount"], refund=False, key=line["id"])

    def _post(self, f: Finding, p: dict, amount: int, *, refund: bool, key: str) -> Finding:
        left = p["captured_amount"] - p["refunded_amount"]
        if amount > left:
            raise Refused(f"amount {amount} is more than the {left} paise still held")
        if p["id"] in self.corrected or key in self.corrected:
            raise Refused("this payment already has a proposed correction")
        if refund:
            legs = refund_legs(p["captured_amount"], p["refunded_amount"], amount)
        else:  # the merchant bears it and our fee stays, so what the bank owes us falls
            legs = [
                Leg("merchant_payable", "debit", amount),
                Leg("customer_funds_receivable", "credit", amount),
            ]
        assert_balanced(legs)
        self.corrected |= {p["id"], key}
        return replace(
            f,
            payment_id=p["id"],
            amount=amount,
            legs=[leg._asdict() for leg in legs],
            second_approval=amount >= SECOND_APPROVAL_PAISE,
        )
