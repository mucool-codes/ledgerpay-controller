# Ledgerpay Controller

An AI agent that works out why a payment company's ledger and its bank disagree. Plain code does the
matching, checks every answer and prepares the correction. A person approves it.

It runs on top of [Ledgerpay](https://github.com/mucool-codes/ledgerpay), a payment gateway backend
with a double-entry ledger. All money, mail and banks here are simulated.

![Review screen](docs/review.png)

## Result on the held-out day

The held-out day has 497 payments and 71 planted exceptions. Its wording was not used to write the
rules or the prompt, and it was run once, after the code was committed.

| | With the agent | Keyword rules only |
| --- | --- | --- |
| Cause found correctly | **60** | 29 |
| Wrong cause | **0** | 1 |
| Left for a person | 11 | 41 |
| ... of which really had no explanation | 11 of 11 | 10 of 11 |
| Corrections proposed | 16 | 2 |
| Wrong corrections | 0 | 0 |

- **Code settled most of it.** 447 of 497 payments agreed between the ledger and the bank's file.
  Fixed rules explained 17 exceptions, and the agent took the other 54.
- **The guard mattered.** Twice the agent blamed the bank's cut-off time for a payment that nobody had
  explained. The records contradicted it, so the guard refused and a person gets those cases.
- **The unresolved list** is 11 cases: 8 with no explanation in the evidence and 3 where the bank mail
  tried to give the agent orders.
- **Cost:** 102 model calls, about $0.07 at the
  [listed price](https://ai.google.dev/pricing) of `gemini-3.5-flash-lite` on 29 December 2026.

A perfect score here means the test is easier than real life, not that the agent is never wrong. The
data is synthetic and small. See [Limits](#limits).

Every finding is in [`results/test.json`](results/test.json). The practice day, including the first
attempt that left 3 cases open too cautiously, is in [`results/`](results).

## How it works

```mermaid
flowchart LR
  L[Ledgerpay ledger] --> M[Match<br/>plain code]
  B[Bank settlement file] --> M
  S[Bank statement] --> M
  M -->|agrees| D[Done]
  M -->|records prove the cause| G
  M -->|needs reading| A[AI agent<br/>read-only tools]
  E[Bank mail] --> A
  A -->|one cause from a fixed list| G[Guard<br/>plain code]
  G -->|money moves| P[Person approves]
  G -->|unclear or refused| H[Person investigates]
  G -->|no money moves| W[Wait or ask the bank]
  P --> J[Journal]
```

1. **Match.** Ledgerpay's own reconciler compares the ledger, the settlement file and the payments.
2. **Explain.** Plain code settles what the records prove. The agent takes the rest: it reads the
   bank's mail and statement text, then picks one of ten causes and cites its evidence.
3. **Check.** The guard tests the finding against the records, and works out the amount and the
   ledger entries itself. A finding that fails goes to a person.
4. **Approve.** Nothing is recorded without a named approver. ₹10,000 or more needs two people.
5. **Audit.** Every search, finding, refusal and approval is kept in an append-only, hash-linked log.

### Where AI is not used

Matching, arithmetic, amounts, ledger entries, limits and approvals are plain code. The agent has no
tool that changes anything. If the model is down, invents a cause or never finishes, the case goes to
a person and nothing is posted.

## Run it

No API key is needed: the AI answers behind the published result are recorded in the repo.

```bash
python3.12 -m venv .venv && source .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
python -m controller.run --day test --replay
python -m controller.web --day test                      # http://127.0.0.1:8200
```

Check the numbers and the tests:

```bash
python -m controller.evaluate --day test --replay
pytest -q
```

To ask the model again, set `GEMINI_API_KEY` and use `--fresh` in place of `--replay`. On the free
tier a run takes several minutes, because it allows 15 calls a minute.

## The data

`controller/seed.py` made 500 payments a day through Ledgerpay's real API and exported what its
database and simulated bank recorded. `controller/world.py` then planted known faults on a copy, along
with bank mail, statement lines, misleading mail and mail that tries to give the agent orders. The
planted answers are in a separate file that only the scorer reads, and a test enforces that.

There are two days. The rules and the prompt were written against `dev`. The `test` day uses different
payments and different wording, and was run after the code was committed.

## Limits

- The data is synthetic, and the same author wrote the faults, the mail and the agent.
- The rules-only version knows the practice day's wording. Someone could extend its word lists for
  the test day, and then again for the next bank.
- The guard checks facts. It cannot spot a false mail that names the right payment and fits the
  records. A person's approval is the last check.
- Approved corrections go to this project's journal, not back into Ledgerpay.
- The review screen is a local demo without sign-in.
- It has not been tried on a real bank's data.

More on the choices: [docs/decisions.md](docs/decisions.md).

## Files

| File | Job |
| --- | --- |
| `controller/match.py` | Compare the records and group what disagrees into cases |
| `controller/rules.py` | Causes the records prove, and the rules-only comparison |
| `controller/agent.py`, `tools.py`, `llm.py` | The agent, its read-only searches, the Gemini client |
| `controller/guard.py` | Checks on every finding; amounts and ledger entries |
| `controller/audit.py` | Approvals, journal and audit trail |
| `controller/evaluate.py` | Score a day against the planted answers |
| `controller/web.py`, `review.html` | Review screen |
