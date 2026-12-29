"""The guard must hold even when the agent is wrong, so these tests play a wrong agent."""

from dataclasses import replace

import pytest

from controller.findings import Finding
from controller.guard import Guard
from controller.match import match


def first(ev, kind, where=lambda c: True):
    return next(c for c in match(ev).cases if kind in c.kinds and where(c))


def refund_case(ev):
    case = first(ev, "settlement_state_mismatch")
    acq, pid = ev.payments[case.id]["acquirer_ref"], case.id
    mail = next(
        m["id"] for m in ev.mail.values() if any(x[-6:] in m["subject"] + m["body"] for x in (acq, pid))
    )
    return case, mail


def chargeback_case(ev):
    case = first(ev, "statement_unmatched_debit", lambda c: "CHARGEBACK" in c.messages[0])
    text = ev.statement[case.id]["narration"]
    pid = next(
        p["id"]
        for p in ev.payments.values()
        if p["id"][-6:] in text or (p["acquirer_ref"] or "-" * 9)[-6:] in text
    )
    return case, pid


def test_refund_amount_and_legs_come_from_the_records(ev):
    case, mail = refund_case(ev)
    f = Guard(ev).check(case, Finding(case.id, "bank_refund", case.id, [mail]), {mail})
    assert f.blocked is None
    gap = ev.rows_for(case.id)[0].refunded_amount - ev.payments[case.id]["refunded_amount"]
    assert f.amount == gap
    debits = sum(x["amount"] for x in f.legs if x["direction"] == "debit")
    credits = sum(x["amount"] for x in f.legs if x["direction"] == "credit")
    assert debits == credits == gap


def test_evidence_that_was_never_read_is_refused(ev):
    case, mail = refund_case(ev)
    f = Guard(ev).check(case, Finding(case.id, "bank_refund", case.id, [mail]), set())
    assert f.cause == "unexplained" and "never read" in f.blocked and not f.legs


def test_mail_about_another_payment_is_refused(ev):
    case, _ = refund_case(ev)
    other = next(m["id"] for m in ev.mail.values() if "maintenance" in m["subject"])
    f = Guard(ev).check(case, Finding(case.id, "bank_refund", case.id, [other]), {other})
    assert f.cause == "unexplained" and "no cited mail" in f.blocked
    assert f.proposed_cause == "bank_refund"


def test_the_same_money_is_never_corrected_twice(ev):
    case, pid = chargeback_case(ev)
    guard, f = Guard(ev), Finding(case.id, "chargeback", pid, [case.id])
    assert guard.check(case, f, set()).legs
    assert "already" in guard.check(case, f, set()).blocked


def test_chargeback_on_a_payment_the_bank_did_not_name(ev):
    case, pid = chargeback_case(ev)
    big = max(ev.payments.values(), key=lambda p: p["captured_amount"])["id"]
    assert big != pid
    f = Guard(ev).check(case, Finding(case.id, "chargeback", big, [case.id]), set())
    assert "does not name" in f.blocked


def test_chargeback_larger_than_what_is_held(ev):
    case, pid = chargeback_case(ev)
    ev.payments[pid]["refunded_amount"] = 1
    f = Guard(ev).check(case, Finding(case.id, "chargeback", pid, [case.id]), set())
    assert "more than" in f.blocked


def test_timing_needs_a_capture_after_the_last_settled_one(ev):
    last = ev.last_settled_capture
    early = first(ev, "settlement_missing", lambda c: ev.payments[c.id]["captured_at"] < last)
    assert Guard(ev).check(early, Finding(early.id, "timing_cutoff", early.id), set()).blocked


def test_two_rows_that_both_fit_are_not_linked(ev):
    stray = first(ev, "settlement_unknown_payment", lambda c: len(c.id) < 25)
    row = ev.rows_for(stray.id)[0]
    pid = next(
        p["id"]
        for p in ev.payments.values()
        if not ev.rows_for(p["id"])
        and (p["captured_amount"], p["merchant_id"]) == (row.captured_amount, row.merchant_id)
    )
    f = Finding(stray.id, "garbled_reference", pid)
    assert Guard(ev).check(stray, f, set()).blocked is None
    ev.rows.append(replace(row, line=9999, request_id="pay_ANOTHER", payment_id="pay_ANOTHER"))
    assert "2 stray" in Guard(ev).check(stray, f, set()).blocked


@pytest.mark.parametrize("cause", ["nonsense", "duplicate_bank_row", "short_settled"])
def test_causes_the_records_contradict(ev, cause):
    case, mail = refund_case(ev)
    assert Guard(ev).check(case, Finding(case.id, cause, case.id, [mail]), {mail}).blocked
