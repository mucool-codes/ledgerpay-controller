"""The review screen: what was found, why, and the approve and reject buttons.

    python -m controller.web        # http://127.0.0.1:8200

A local demo without sign-in: the approver types a name. It listens on this computer only.
"""

from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

from .audit import Book, NotAllowed
from .findings import CAUSES
from .match import load_evidence, match

PAGE = Path(__file__).with_name("review.html")


class Decision(BaseModel):
    person: str
    approve: bool


def create_app(book: Book, day: str) -> FastAPI:
    app = FastAPI(title="Ledgerpay Controller")
    ev = load_evidence(day)
    matched = match(ev)
    cases = {c.id: c for c in matched.cases}

    @app.middleware("http")
    async def same_site_only(request: Request, call_next: Any) -> Any:
        # Another website open in the same browser must not be able to press Approve.
        host = request.headers.get("host", "").split(":")[0]
        origin = request.headers.get("origin")
        if host not in {"127.0.0.1", "localhost", "testserver"} or (
            origin and origin.split("//")[-1] != request.headers.get("host")
        ):
            return JSONResponse({"detail": "not allowed from here"}, status_code=403)
        return await call_next(request)

    @app.get("/")
    def page() -> FileResponse:
        return FileResponse(PAGE)

    @app.get("/api/day")
    def summary() -> dict[str, Any]:
        found = book.findings()
        for f in found:
            f["problem"] = list(cases[f["case_id"]].messages)
            f["meaning"] = CAUSES[f["cause"]][1]
        touched = set(cases) & set(ev.payments)
        return {
            "day": day,
            "payments": matched.payments_checked,
            "matched": matched.payments_checked - len(touched),
            "causes": Counter(f["cause"] for f in found),
            "findings": found,
            "audit_rows": book.verify(),
        }

    @app.get("/api/cases/{case_id}")
    def case(case_id: str) -> dict[str, Any]:
        trail = book.trail(case_id)
        if not trail:
            raise HTTPException(404, "no such case")
        cited = trail and next(t["detail"] for t in trail if t["event"] == "finding")
        ids = cited["evidence_ids"]
        evidence = [ev.mail[i] for i in ids if i in ev.mail]
        return {"trail": trail, "mail": evidence}

    @app.post("/api/cases/{case_id}/decision")
    def decide(case_id: str, body: Decision) -> dict[str, str]:
        try:
            return {"status": book.decide(case_id, body.person, body.approve)}
        except NotAllowed as exc:
            raise HTTPException(409, str(exc)) from None

    return app


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", type=Path, default=Path("controller.db"))
    ap.add_argument("--day", default="test")
    ap.add_argument("--port", type=int, default=8200)
    args = ap.parse_args()
    if not args.book.exists():
        raise SystemExit("run `python -m controller.run --replay` first")
    uvicorn.run(create_app(Book(args.book), args.day), host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
