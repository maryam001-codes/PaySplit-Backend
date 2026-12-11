import json
from pathlib import Path

from app.main import app


def test_openapi_schema_contains_core_paths() -> None:
    schema = app.openapi()
    paths = set(schema.get("paths", {}).keys())
    expected = {
        "/health",
        "/api/v1/auth/register",
        "/api/v1/auth/login",
        "/api/v1/profile",
        "/api/v1/kyc/start",
        "/api/v1/salary-account/provision",
        "/api/v1/wallets",
        "/api/v1/beneficiaries",
        "/api/v1/split-rules",
        "/api/v1/split-rules/preview",
        "/api/v1/splits/run-now",
        "/api/v1/transfers",
        "/api/v1/dashboard",
        "/api/v1/transactions",
        "/api/v1/statements/export.csv",
        "/api/v1/webhooks/kyc/dojah",
        "/api/v1/webhooks/payments/{provider}",
    }
    assert expected.issubset(paths)


def test_exported_openapi_json_is_valid() -> None:
    path = Path("docs/openapi.json")
    assert path.exists()
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["info"]["title"] == "PaySplit API"
