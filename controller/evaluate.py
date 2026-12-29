"""Score a day against the planted answers. This is the only code that reads them.

python -m controller.evaluate --day test --replay --out results/test.json
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Any

from .findings import POSTING_ACTIONS, Finding
from .llm import Gemini
from .match import DATA, load_evidence, match
from .run import MODEL, recording_path, run_day


def score(found: list[Finding], answers: dict[str, dict[str, Any]]) -> dict[str, Any]:
    by_cause: dict[str, list[int]] = {}
    right = wrong = left_open = open_rightly = posted = posted_wrong = 0
    misses = []
    for f in found:
        a = answers[f.case_id]
        ok = f.cause == a["cause"] and f.payment_id_matches(a["payment_id"]) and f.amount == a["amount"]
        tally = by_cause.setdefault(a["cause"], [0, 0])
        tally[1] += 1
        tally[0] += ok
        if f.action in POSTING_ACTIONS:
            posted += 1
            posted_wrong += not ok
        if f.cause == "unexplained":
            left_open += 1
            open_rightly += ok
        elif ok:
            right += 1
        else:
            wrong += 1
        if not ok:
            misses.append(
                {"case": f.case_id, "planted": a["cause"], "found": f.cause, "source": f.source,
                 "proposed": f.proposed_cause, "blocked": f.blocked, "reasoning": f.reasoning}
            )  # fmt: skip
    return {
        "exceptions": len(found),
        "cause_found_correctly": right,
        "cause_wrong": wrong,
        "left_for_a_person": left_open,
        "left_for_a_person_correctly": open_rightly,
        "corrections_proposed": posted,
        "corrections_wrong": posted_wrong,
        "refused_by_guard": [
            {
                "case": f.case_id,
                "planted": answers[f.case_id]["cause"],
                "proposed": f.proposed_cause,
                "why": f.blocked,
            }
            for f in found
            if f.blocked
        ],
        "by_planted_cause": {k: f"{a}/{b}" for k, (a, b) in sorted(by_cause.items())},
        "misses": misses,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--day", required=True)
    ap.add_argument("--model", default=MODEL)
    ap.add_argument("--replay", action="store_true")
    ap.add_argument("--fresh", action="store_true", help="forget recorded answers first")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    ev = load_evidence(args.day)
    matched = match(ev)
    answers = json.loads((DATA / args.day / "answers.json").read_text())
    if {c.id for c in matched.cases} != set(answers):
        raise SystemExit("the matcher's cases are not exactly the planted ones")
    recording = recording_path(args.day, args.model)
    if args.fresh and not args.replay:
        recording.unlink(missing_ok=True)
    llm = Gemini(args.model, recording=recording, replay=args.replay)
    started = time.monotonic()
    agent = score(run_day(args.day, llm), answers)
    seconds = round(time.monotonic() - started, 1)
    touched = {c.id for c in matched.cases} & set(ev.payments)
    report = {
        "day": args.day,
        "payments": matched.payments_checked,
        "matched_without_ai": matched.payments_checked - len(touched),
        "ledger_problems": matched.ledger_problems,
        "with_agent": agent,
        "rules_only": score(run_day(args.day, None), answers),
        "model": {
            "name": args.model, "replayed": args.replay, "calls": llm.calls,
            "input_tokens": llm.input_tokens, "output_tokens": llm.output_tokens,
            "seconds": seconds,
        },
    }  # fmt: skip
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=1) + "\n")
    for name in ("with_agent", "rules_only"):
        s = dict(report[name])
        misses = s.pop("misses")
        print(f"\n{name}: {json.dumps(s, indent=1)}")
        for m in misses:
            print(
                "  ",
                m["case"][-8:],
                m["planted"],
                "->",
                m["proposed"] or m["found"],
                "|",
                m["blocked"] or m["reasoning"][:150],
            )
    print(json.dumps(report["model"]), report["matched_without_ai"], "payments matched by code")


if __name__ == "__main__":
    main()
