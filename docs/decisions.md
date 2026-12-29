# Decisions

Short records of the choices most likely to be questioned.

## 1. The AI names a cause. It never names an action, an amount or an account

Each of the ten causes leads to one fixed action in `findings.py`. Amounts come from the bank's row
or statement line, and ledger legs from Ledgerpay's own posting rules. So a wrong answer from the
model can point at the wrong cause, but it cannot invent a sum of money.

**Cost:** a cause outside the list always goes to a person.

## 2. Plain code settles whatever the records prove

A row listed twice, a different captured amount, or a payment captured after the bank's last settled
one needs no reading. Those cases never reach the model. The model gets the ones whose explanation
is written in someone's words.

## 3. Code does the first searches, not the agent

The first version let the agent search one step at a time, about five model calls a case. The free
Gemini tier allows 15 calls a minute, and the run failed with HTTP 429. Now code runs the obvious
searches and puts the results in the first message. The agent still has the search tools for when
something is missing.

## 4. The guard does not trust the finding

Every finding is checked against the records again: was the cited evidence really read, does the mail
name this payment, does the bank's file agree, is the amount still held, was the same money already
corrected. A finding that fails becomes "unexplained", with the reason kept in the audit trail.

**Limit:** the guard checks facts. It cannot tell a false mail from a true one if both name the right
payment and fit the records. That is why a person approves every correction.

## 5. Open is better than wrong

The prompt and the guard both prefer leaving a case to a person. The report counts wrong findings and
open cases separately, because a wrong correction costs more than a short queue.

## 6. The held-out day uses different words

If the practice day and the test day shared their wording, keyword rules would look perfect and prove
nothing. The two vocabularies are in `wording.py`. The rules and prompt were written against `dev`,
committed, and then run on `test`.

**Limit:** the same author wrote both, and the mail is invented. Real bank mail will be messier.

## 7. A chargeback debits the merchant and keeps our fee

`merchant_payable` is debited and `customer_funds_receivable` is credited for the full amount.
Whether a gateway returns its fee on a chargeback is a business rule. Ledgerpay has no chargeback
posting yet, so this one is an assumption.

## 8. Corrections go to a journal here, not into Ledgerpay

Ledgerpay has no API for corrections, and writing to its tables from outside would go around the
rules that protect them. Approved corrections are kept in this project's own journal.
