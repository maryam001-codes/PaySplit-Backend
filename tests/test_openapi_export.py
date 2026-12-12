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


def test_postman_collection_covers_every_endpoint() -> None:
    from scripts.export_postman import build_collection

    schema = app.openapi()
    operations = {(m.upper(), p) for p, ops in schema["paths"].items() for m in ops}
    committed = json.loads(Path("docs/postman_collection.json").read_text(encoding="utf-8"))
    # The committed file must match what the generator produces now.
    assert committed == build_collection(schema), "Run: python -m scripts.export_postman"
    count = sum(len(folder["item"]) for folder in committed["item"])
    assert count == len(operations)


def test_committed_openapi_matches_app() -> None:
    assert json.loads(Path("docs/openapi.json").read_text(encoding="utf-8")) == app.openapi(), (
        "Run: python -m scripts.export_openapi"
    )
