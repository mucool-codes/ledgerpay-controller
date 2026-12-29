"""The closed list of causes, and the one action each cause leads to.

The agent picks a cause. It never picks an action, an amount or a ledger entry.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

# cause -> (action, what it means)
CAUSES: dict[str, tuple[str, str]] = {
    "timing_cutoff": ("wait", "captured after the bank closed today's file"),
    "omitted_by_bank": ("wait", "the bank confirms it left this payment out and will send it later"),
    "duplicate_bank_row": ("query_bank", "the bank listed the same payment twice"),
    "short_settled": ("query_bank", "the bank settled a different captured amount from ours"),
    "bank_refund": ("post_refund", "the bank confirms a real refund that our ledger does not have"),
    "bank_refund_error": ("query_bank", "the bank shows a refund it says was a mistake"),
    "not_our_payment": ("query_bank", "the bank confirms the row belongs to someone else"),
    "garbled_reference": ("link_reference", "the bank's row is our payment with a damaged reference"),
    "chargeback": ("post_chargeback", "the cardholder's bank took the money back"),
    "unexplained": ("escalate", "nothing in the evidence explains it; a person must look"),
}
POSTING_ACTIONS = {"post_refund", "post_chargeback"}


@dataclass
class Finding:
    case_id: str
    cause: str
    payment_id: str | None = None
    evidence_ids: list[str] = field(default_factory=list)
    reasoning: str = ""
    source: str = "rules"  # rules | agent
    amount: int | None = None  # set by the guard, never by the agent
    legs: list[dict[str, Any]] = field(default_factory=list)
    blocked: str | None = None  # why the guard refused the original finding
    proposed_cause: str | None = None  # the original finding, when the guard refused it
    second_approval: bool = False

    @property
    def action(self) -> str:
        return CAUSES[self.cause][0]

    def payment_id_matches(self, expected: str | None) -> bool:
        """An open case has no payment to get right: naming the one it is about is fine."""
        return self.cause == "unexplained" or self.payment_id == expected

    def to_dict(self) -> dict[str, Any]:
        return {**asdict(self), "action": self.action}
