"""Provider test-mode smoke checks.

This may create test virtual-account and transfer records. Never use live keys.
Run: python -m scripts.smoke_payment
"""

import asyncio
import hashlib
import hmac
import json
import time
import uuid

from app.adapters.payments.factory import get_payment_provider
from app.core.config import get_settings
from app.ports.payment import PaymentProviderError, TransferRecipient


async def run_smoke() -> int:
    settings = get_settings()
    provider_name = settings.payment_provider.strip().lower()
    expected_prefix = {"paystack": "sk_test_", "hepaid": "hp_test_sk_"}.get(provider_name)
    if expected_prefix is None:
        print("[FAIL] Unsupported payment provider.")
        return 1

    secret_key = settings.paystack_secret_key if provider_name == "paystack" else settings.hepaid_secret_key
    if not secret_key.startswith(expected_prefix):
        print(f"[FAIL] {provider_name} key is not a test-mode secret key.")
        return 1

    adapter = get_payment_provider(settings)
    print(f"[INFO] Provider test-key prefix check passed for {provider_name}.")
    failures = 0

    try:
        await adapter.create_virtual_account(
            user_id=f"smoke_{uuid.uuid4().hex[:8]}",
            full_name="PaySplit Smoke Test",
            email="smoke@example.com",
            # Public test BVN from HePaid's own docs example; not a real person's.
            identity_type="bvn",
            identity_number="22222222222",
        )
        print("[PASS] create_virtual_account returned an account; account details suppressed.")
    except PaymentProviderError as exc:
        suffix = f" HTTP {exc.status_code}" if exc.status_code else ""
        print(f"[FAIL] create_virtual_account failed{suffix}.")
        return 1

    print("[UNCONFIRMED] No provider deposit simulation was attempted by this script.")
    print("[INFO] Use the provider's documented test flow to make a test deposit.")

    transfer_reference = f"smoke_{uuid.uuid4().hex}"
    print(f"[INFO] Transfer idempotency reference: {transfer_reference}")
    try:
        transfer = await adapter.initiate_transfer(
            amount_kobo=50_000,
            recipient=TransferRecipient(
                name="Smoke Test Recipient",
                bank_code="058",
                account_number="0123456789",
            ),
            idempotency_key=transfer_reference,
            narration="PaySplit test-environment smoke test",
        )
        print(f"[PASS] initiate_transfer accepted; status={transfer.status.value}.")
        if transfer.status.value == "pending":
            reconciled = await adapter.get_transfer_status(
                provider_reference=transfer.provider_reference
            )
            print(f"[INFO] Reconciled transfer status={reconciled.status.value}.")
        print("[UNCONFIRMED] Provider documentation does not confirm test-transfer settlement.")
    except PaymentProviderError as exc:
        suffix = f" HTTP {exc.status_code}" if exc.status_code else ""
        print(f"[FAIL] initiate_transfer failed{suffix}; do not retry before checking provider records.")
        failures += 1

    if provider_name == "paystack":
        body = json.dumps(
            {"event": "charge.success", "data": {"id": 1, "reference": "smoke_reference"}},
            separators=(",", ":"),
        ).encode()
        signature = hmac.new(secret_key.encode(), body, hashlib.sha512).hexdigest()
        verified = adapter.verify_webhook(
            headers={"x-paystack-signature": signature},
            raw_body=body,
        )
    elif settings.hepaid_webhook_secret:
        timestamp = str(int(time.time()))
        body = json.dumps(
            {
                "id": "evt_smoke",
                "type": "ping",
                "data": {},
            },
            separators=(",", ":"),
        ).encode()
        signature = hmac.new(
            settings.hepaid_webhook_secret.encode(),
            timestamp.encode() + b"." + body,
            hashlib.sha256,
        ).hexdigest()
        verified = adapter.verify_webhook(
            headers={"HePaid-Signature": f"t={timestamp},v1={signature}"},
            raw_body=body,
        )
    else:
        print("[FAIL] HEPAID_WEBHOOK_SECRET is empty; it is not replaced with the API key.")
        failures += 1
        verified = False

    if verified:
        print("[PASS] local webhook signature verification.")
    elif provider_name == "hepaid":
        print("[FAIL] local webhook signature verification.")
        failures += 1

    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run_smoke()))
