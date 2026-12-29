"""Drive a running Ledgerpay through its public API, then export what it recorded.

    python -m controller.seed --out data/base/dev.json --payments 500 --seed 101

Everything in the export was produced by Ledgerpay itself: the payments and ledger totals come
from its database (through the reconciler's own query) and the settlement file comes from its
simulated bank. Faults are planted later, by ``controller.world``, on a copy.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import uuid
from pathlib import Path

import httpx
from services.reconciler.ledger_checks import load_payment_facts
from sqlalchemy.ext.asyncio import create_async_engine

KEYS = ["lp_test_dev_merchant_a_key", "lp_test_dev_merchant_b_key"]  # public dev-only keys


async def _post(client: httpx.AsyncClient, path: str, key: str, body: dict | None) -> dict:
    headers = {"Authorization": f"Bearer {key}", "Idempotency-Key": uuid.uuid4().hex}
    for attempt in range(6):
        r = await client.post(path, json=body, headers=headers)
        if r.status_code not in (429, 503):
            r.raise_for_status()
            return r.json()
        await asyncio.sleep(0.5 * 2**attempt)
    raise RuntimeError(f"{path} still refused after retries")


async def one_payment(client: httpx.AsyncClient, rng: random.Random) -> str:
    key = rng.choice(KEYS)
    # Prices as shops set them: whole rupees, often ending in 9, sometimes with paise.
    rupees = int(rng.lognormvariate(6.6, 0.9)) + 49
    amount = rupees * 100 + rng.choice([0, 0, 0, 50, 99])
    roll, part = rng.random(), rng.uniform(0.2, 0.8)
    p = await _post(client, "/v1/payments", key, {"amount": amount})
    if p["status"] != "authorized" or roll < 0.05:
        return p["id"]
    if roll < 0.08:
        await _post(client, f"/v1/payments/{p['id']}/void", key, None)
        return p["id"]
    await _post(client, f"/v1/payments/{p['id']}/capture", key, {})
    if roll > 0.96:
        await _post(client, f"/v1/payments/{p['id']}/refunds", key, {})
    elif roll > 0.92:
        await _post(client, f"/v1/payments/{p['id']}/refunds", key, {"amount": int(amount * part)})
    return p["id"]


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--payments", type=int, default=500)
    ap.add_argument("--seed", type=int, required=True)
    ap.add_argument("--api", default="http://localhost:8000")
    ap.add_argument("--bank", default="http://localhost:8090")
    args = ap.parse_args()
    db = os.environ.get(
        "LEDGERPAY_DATABASE_URL",
        "postgresql+asyncpg://ledgerpay:ledgerpay@localhost:5432/ledgerpay",
    )
    rng = random.Random(args.seed)
    seeds = [rng.random() for _ in range(args.payments)]
    gate = asyncio.Semaphore(8)

    async with httpx.AsyncClient(base_url=args.api, timeout=30) as client:

        async def run(s: float) -> str:
            async with gate:
                return await one_payment(client, random.Random(s))

        ids = set(await asyncio.gather(*(run(s) for s in seeds)))

    await asyncio.sleep(3)  # captures and refunds reach the bank through a background report
    engine = create_async_engine(db)
    async with engine.connect() as conn:
        facts = [f for f in await load_payment_facts(conn) if f.id in ids]
    await engine.dispose()
    csv_text = httpx.get(f"{args.bank}/v1/settlement", timeout=30).text
    header, *rows = csv_text.splitlines()
    settlement = [header] + [r for r in rows if r.split(",")[1] in ids]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    payments = [{**f.__dict__, "updated_at": f.updated_at.isoformat()} for f in facts]
    args.out.write_text(
        json.dumps({"payments": payments, "settlement_csv": "\n".join(settlement) + "\n"}, indent=1)
    )
    print(f"{len(payments)} payments, {len(settlement) - 1} settlement rows -> {args.out}")


if __name__ == "__main__":
    asyncio.run(main())
