r"""The admin wallet form's requests against the INSTALLED system: commit, safe resend, refusals, back to the start balance.

WRITES two ledger transactions (+1000, -1000) and their audit events for E2E_USER_ID; the balance ends where it started.
Requests go through the real app (routing, validation, error envelope); only the admin sign-in is replaced, and every
read-back uses a fresh session, so a route that answers without committing fails here.

E2E_USER_ID is an active Main Store customer (the route answers 404 for the owner's own membership); E2E_ADMIN_ID is a
super admin. Run on the server:
  docker exec -i -e E2E_CONFIRM=writes-real-data -e E2E_USER_ID=<uuid> -e E2E_ADMIN_ID=<uuid> melorin-api-1 python - \
    < scripts/live_e2e_wallet_adjust.py
"""

from __future__ import annotations

import asyncio
import os
import sys
import uuid

import httpx
from sqlalchemy import func, select

import melorin.models  # noqa: F401  (registers every table)
from melorin.app import app
from melorin.core import db
from melorin.core.deps import Session, main_store, require_admin_session
from melorin.kernel.models.identity import User
from melorin.kernel.models.system import AuditEvent
from melorin.kernel.models.wallet import LedgerEntry, LedgerTransaction

AMOUNT = 1000
FAILED: list[str] = []


def check(name: str, ok: bool, detail: object = "") -> None:
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  [{detail}]" if detail != "" else ""), flush=True)
    if not ok:
        FAILED.append(name)


def error_code(response: httpx.Response) -> str:
    try:
        body = response.json()
        return str((body.get("error") or body).get("code", response.status_code))
    except (ValueError, AttributeError):
        return str(response.status_code)


async def counts(keys: list[str]) -> tuple[int, int, int]:
    """(transactions for these keys, sum of their entries, audit events naming them), read in a fresh session."""
    async with db.session_factory()() as s:
        store = await main_store(s)
        stored = [f"main-store-adjust:{store.id}:{k}" for k in keys]
        ids = list(await s.scalars(select(LedgerTransaction.id).where(LedgerTransaction.idempotency_key.in_(stored))))
        total = await s.scalar(select(func.coalesce(func.sum(LedgerEntry.amount), 0)).where(LedgerEntry.transaction_id.in_(ids)))
        audits = await s.scalar(
            select(func.count())
            .select_from(AuditEvent)
            .where(
                AuditEvent.action == "main_store.customer_wallet_adjusted",
                AuditEvent.data["transaction_id"].as_string().in_([str(i) for i in ids]),
            )
        )
        return len(ids), int(total), int(audits)


async def main() -> int:
    if os.environ.get("E2E_CONFIRM") != "writes-real-data":
        print("refused: set E2E_CONFIRM=writes-real-data")
        return 2
    user_id = uuid.UUID(os.environ["E2E_USER_ID"])
    admin_id = uuid.UUID(os.environ["E2E_ADMIN_ID"])
    path = f"/api/v1/admin/users/{user_id}/wallet"
    keys = [f"e2e-{uuid.uuid4()}", f"e2e-{uuid.uuid4()}", f"e2e-{uuid.uuid4()}"]
    credit_key, debit_key, refused_key = keys

    async def signed_in(session: Session):
        return await session.get(User, admin_id)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://api") as client:

        async def balance() -> int:
            return int((await client.get(path)).json()["balance"])

        async def post(amount: int, key: str, reason: str = "آزمایش خودکار اصلاح کیف پول") -> httpx.Response:
            return await client.post(path, json={"amount": amount, "reason": reason, "reference": None, "idempotency_key": key})

        anonymous_read = await client.get(path)
        anonymous_write = await post(AMOUNT, refused_key)
        check("anonymous read is refused", anonymous_read.status_code in (401, 403), anonymous_read.status_code)
        check("anonymous write is refused", anonymous_write.status_code in (401, 403), anonymous_write.status_code)

        app.dependency_overrides[require_admin_session] = signed_in
        start = None
        try:
            start = await balance()
            first = await post(AMOUNT, credit_key)
            check("credit accepted", first.is_success and first.json()["created"] is True, error_code(first))
            check("credit is committed", await balance() == start + AMOUNT)

            again = await post(AMOUNT, credit_key)
            check("same key resent is a replay", again.is_success and again.json()["created"] is False, error_code(again))
            check("resend posts nothing", await balance() == start + AMOUNT)

            reused = await post(AMOUNT + 1, credit_key)
            check("same key, other amount refused", error_code(reused) == "IDEMPOTENCY_KEY_REUSE", error_code(reused))
            overdraw = await post(-(start + AMOUNT + 1), refused_key)
            check("debit below zero refused", error_code(overdraw) == "INSUFFICIENT_FUNDS", error_code(overdraw))
            blank = await post(AMOUNT, refused_key, reason="   ")
            check("blank reason refused", blank.status_code in (400, 422), blank.status_code)
            check("refusals move no money", await balance() == start + AMOUNT)

            back = await post(-AMOUNT, debit_key)
            check("debit accepted", back.is_success and back.json()["created"] is True, error_code(back))
        finally:
            # Leave the wallet as found, even when a check above failed.
            if start is not None:
                left = await balance() - start
                if left:
                    await post(-left, f"e2e-restore-{uuid.uuid4()}")
                check("balance is back to the start", await balance() == start, start)
            app.dependency_overrides.pop(require_admin_session, None)

    found, total, audits = await counts(keys)
    check("exactly two ledger transactions", found == 2, found)
    check("their entries balance to zero", total == 0, total)
    check("each has one audit event", audits == 2, audits)
    print(f"\n{len(FAILED)} failed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
