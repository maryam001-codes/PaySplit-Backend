from app.core.logging import REDACTED, redact_sensitive


def test_redact_sensitive_masks_secrets_and_pii() -> None:
    sample = {
        "user_id": "123",
        "bvn": "22222222222",
        "nin": "70123456789",
        "nested": {"hepaid_secret_key": "hp_test_123", "ok": "value"},
    }
    redacted = redact_sensitive(sample)
    assert redacted["user_id"] == "123"
    assert redacted["bvn"] == REDACTED
    assert redacted["nin"] == REDACTED
    assert redacted["nested"]["hepaid_secret_key"] == REDACTED
    assert redacted["nested"]["ok"] == "value"
