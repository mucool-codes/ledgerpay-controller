import sqlite3

import pytest

from controller.audit import Book, NotAllowed
from controller.findings import Finding


def finding(second=False):
    return Finding(
        "BSL-007",
        "chargeback",
        "pay_1",
        amount=500,
        second_approval=second,
        legs=[
            {"account": "merchant_payable", "direction": "debit", "amount": 500},
            {"account": "customer_funds_receivable", "direction": "credit", "amount": 500},
        ],
    )


def journal(book):
    return book.db.execute("SELECT COUNT(*) FROM journal").fetchone()[0]


def test_nothing_is_posted_until_a_person_approves():
    book = Book(":memory:")
    book.add(finding(), [])
    assert journal(book) == 0
    assert book.decide("BSL-007", "Asha", True) == "approved"
    assert journal(book) == 2
    with pytest.raises(NotAllowed):
        book.decide("BSL-007", "Asha", True)
    assert journal(book) == 2


def test_rejecting_posts_nothing():
    book = Book(":memory:")
    book.add(finding(), [])
    assert book.decide("BSL-007", "Asha", False) == "rejected"
    assert journal(book) == 0


def test_large_corrections_need_two_different_people():
    book = Book(":memory:")
    book.add(finding(second=True), [])
    assert book.decide("BSL-007", "Asha", True) == "waiting"
    with pytest.raises(NotAllowed):
        book.decide("BSL-007", " asha ", True)
    assert journal(book) == 0
    assert book.decide("BSL-007", "Ravi", True) == "approved"


def test_findings_that_move_no_money_cannot_be_approved():
    book = Book(":memory:")
    book.add(Finding("pay_2", "unexplained"), [])
    with pytest.raises(NotAllowed):
        book.decide("pay_2", "Asha", True)


def test_the_trail_refuses_edits_and_notices_forced_ones():
    book = Book(":memory:")
    book.add(finding(), [{"tool": "search_mail"}])
    book.decide("BSL-007", "Asha", True)
    assert book.verify() == 3
    for sql in ("UPDATE audit SET actor = 'x'", "DELETE FROM audit"):
        with pytest.raises(sqlite3.DatabaseError):
            book.db.execute(sql)
    book.db.execute("DROP TRIGGER audit_no_update")
    book.db.execute("UPDATE audit SET actor = 'x' WHERE n = 2")
    with pytest.raises(ValueError, match="row 2"):
        book.verify()
