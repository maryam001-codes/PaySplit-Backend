"""Live sandbox smoke test for PaymentProvider (HePaid primary, Paystack fallback).

Loads credentials via app.core.config.get_settings() from .env. Never prints secrets.
Run: python -m scripts.smoke_payment
"""

import asyncio
import hashlib
import hmac
import json
import uuid

from app.adapters.payments.factory import get_payment_provider
from app.core.config import get_settings
from app.ports.payment import PaymentProviderError, TransferRecipient


async def run_smoke() -> int:
    settings = get_settings()
    adapter = get_payment_provider(settings)
    print(f"Running PaymentProvider smoke test for: {adapter.provider_name}")

    # 1. Create virtual account
    try:
        va = await adapter.create_virtual_account(
            user_id=f"smoke_{uuid.uuid4().hex[:8]}",
            full_name="Smoke Test User",
            email="smoke@example.com",
        )
        print(f"[PASS] create_virtual_account -> {va.account_number} ({va.bank_name})")
    except PaymentProviderError as exc:
        print(f"[FAIL] create_virtual_account -> {exc}")
        return 1

    # 2. Simulate pay-in (when supported via REST)
    ref = f"smoke_payin_{uuid.uuid4().hex[:10]}"
    try:
        payin = await adapter.simulate_pay_in(
            account_number=va.account_number,
            amount_kobo=100_000,
            reference=ref,
        )
        print(f"[PASS] simulate_pay_in -> {payin.provider_tx_ref} ({payin.status})")
    except PaymentProviderError as exc:
        print(f"[INFO/FAIL] simulate_pay_in -> {exc}")

    # 3. Initiate transfer
    idem_key = f"smoke_tr_{uuid.uuid4().hex[:10]}"
    try:
        tr = await adapter.initiate_transfer(
            amount_kobo=50_000,
            recipient=TransferRecipient(name="Smoke Recipient", bank_code="058", account_number="0123456789"),
            idempotency_key=idem_key,
            narration="PaySplit smoke test",
        )
        print(f"[PASS] initiate_transfer -> {tr.provider_reference} ({tr.status.value})")
    except PaymentProviderError as exc:
        print(f"[FAIL] initiate_transfer -> {exc}")
        return 1

    # 4. Webhook signature verification
    if adapter.provider_name == "paystack":
        secret = settings.paystack_secret_key
        body = json.dumps({"event": "charge.success", "data": {"id": 1, "reference": ref}}).encode()
        sig = hmac.new(secret.encode("utf-8"), body, hashlib.sha512).hexdigest()
        verified = adapter.verify_webhook(headers={"x-paystack-signature": sig}, raw_body=body)
    else:
        secret = settings.hepaid_webhook_secret or settings.hepaid_secret_key
        body = json.dumps({"id": "evt_smoke", "event": "payin.confirmed", "data": {"reference": ref}}).encode()
        sig = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
        verified = adapter.verify_webhook(headers={"X-Hepaid-Signature": sig}, raw_body=body)

    print(f"[{'PASS' if verified else 'FAIL'}] verify_webhook -> {verified}")
    return 0 if verified else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run_smoke()))
