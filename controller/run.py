"""Run one day: match, find causes, check them, and queue corrections for a person.

python -m controller.run --day test --replay      # recorded AI answers, no key needed
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from . import rules
from .agent import investigate
from .audit import Book
from .findings import Finding
from .guard import Guard
from .llm import Gemini
from .match import DATA, Case, Evidence, load_evidence, match

MODEL = "gemini-3.5-flash-lite"
Investigated = tuple[Case, Finding, set[str], list[dict[str, Any]]]


def recording_path(day: str, model: str) -> Path:
    return DATA / day / f"recorded-{model}.jsonl"


def find_causes(cases: list[Case], ev: Evidence, llm: Gemini | None) -> list[Investigated]:
    """Plain code first. The rest goes to the agent, or to keyword rules when ``llm`` is None."""

    def one(case: Case) -> Investigated:
        f = rules.certain(case, ev)
        if f:
            return case, f, set(), []
        if llm is None:
            f, seen = rules.guess(case, ev)
            return case, f, seen, []
        return case, *investigate(case, ev, llm)

    with ThreadPoolExecutor(8) as pool:
        return list(pool.map(one, cases))


def run_day(day: str, llm: Gemini | None, book: Book | None = None) -> list[Finding]:
    ev = load_evidence(day)
    guard = Guard(ev)
    out = []
    for case, finding, seen, steps in find_causes(match(ev).cases, ev, llm):
        checked = guard.check(case, finding, seen)
        out.append(checked)
        if book:
            book.add(checked, steps)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--day", default="test")
    ap.add_argument("--model", default=MODEL)
    ap.add_argument("--replay", action="store_true")
    ap.add_argument("--book", type=Path, default=Path("controller.db"))
    args = ap.parse_args()
    args.book.unlink(missing_ok=True)
    llm = Gemini(args.model, recording=recording_path(args.day, args.model), replay=args.replay)
    book = Book(args.book)
    found = run_day(args.day, llm, book)
    waiting = sum(1 for f in found if f.legs)
    print(f"{len(found)} exceptions, {waiting} corrections waiting for approval")
    print(f"{book.verify()} audit rows -> {args.book}")


if __name__ == "__main__":
    main()
