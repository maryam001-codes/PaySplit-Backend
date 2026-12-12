"""Generate docs/postman_collection.json from the live OpenAPI schema.

Every endpoint is included, grouped by tag, with example bodies built from
the request schemas. Run: python -m scripts.export_postman
Import the file into Postman, then set {{baseUrl}} if you are not using the
live Render service. "Log in" saves the access token for all later requests.
"""

import json
from pathlib import Path
import re
from typing import Any

from app.main import app

LIVE_BASE_URL = "https://paysplit-backend-viej.onrender.com"

# Readable example values for common field names (never real personal data).
FIELD_EXAMPLES: dict[str, Any] = {
    "first_name": "Ada",
    "last_name": "Obi",
    "email": "ada@example.com",
    "password": "Password123!",
    "confirm_password": "Password123!",
    "new_password": "NewPassword123!",
    "token": "paste-token-from-email",
    "refresh_token": "{{refreshToken}}",
    "country": "NG",
    "phone_number": "08012345678",
    "id_type": "bvn",
    "id_number": "22222222222",
    "name": "Savings",
    "category": "savings",
    "bank_code": "058",
    "bank_name": "GTBank",
    "account_number": "0123456789",
    "destination_type": "wallet",
    "wallet_id": "{{walletId}}",
    "beneficiary_id": "{{beneficiaryId}}",
    "allocation_method": "percentage",
    "percentage_bps": 1000,
    "amount_kobo": 5_000_000,
    "priority": 1,
    "activate": True,
    "expected_salary_day": 25,
    "salary_amount_kobo": 60_000_000,
}

# Hand-written bodies where field-by-field examples would be contradictory.
BODY_OVERRIDES: dict[tuple[str, str], Any] = {
    ("post", "/api/v1/split-rules"): {
        "name": "Save 10%",
        "destination_type": "wallet",
        "wallet_id": "{{walletId}}",
        "allocation_method": "percentage",
        "percentage_bps": 1000,
        "priority": 1,
        "activate": True,
    },
    ("patch", "/api/v1/split-rules/{rule_id}"): {"allocation_method": "fixed", "amount_kobo": 5_000_000},
    ("post", "/api/v1/beneficiaries"): {
        "name": "Mum",
        "category": "family",
        "bank_code": "058",
        "bank_name": "GTBank",
        "account_number": "0123456789",
    },
}

# Path parameter name -> collection variable.
PATH_VARIABLES = {
    "wallet_id": "walletId",
    "beneficiary_id": "beneficiaryId",
    "rule_id": "ruleId",
    "split_id": "splitId",
    "transfer_id": "transferId",
    "tx_id": "txId",
    "notification_id": "notificationId",
    "provider": "paymentProvider",
}

PUBLIC_PATHS = ("/health", "/api/v1/auth/register", "/api/v1/auth/login", "/api/v1/auth/verify-email",
                "/api/v1/auth/resend-verification", "/api/v1/auth/forgot-password", "/api/v1/auth/reset-password",
                "/api/v1/auth/refresh", "/api/v1/webhooks/")


def _resolve(schema: dict[str, Any], components: dict[str, Any]) -> dict[str, Any]:
    while "$ref" in schema:
        schema = components[schema["$ref"].split("/")[-1]]
    if "anyOf" in schema:
        non_null = [s for s in schema["anyOf"] if s.get("type") != "null"]
        if non_null:
            return _resolve(non_null[0], components)
    if "allOf" in schema and len(schema["allOf"]) == 1:
        return _resolve(schema["allOf"][0], components)
    return schema


def _example(name: str, schema: dict[str, Any], components: dict[str, Any], depth: int = 0) -> Any:
    schema = _resolve(schema, components)
    if name in FIELD_EXAMPLES:
        value = FIELD_EXAMPLES[name]
        if "enum" in schema and value not in schema["enum"]:
            return schema["enum"][0]
        return value
    if "example" in schema:
        return schema["example"]
    if "enum" in schema:
        return schema["enum"][0]
    kind = schema.get("type")
    if kind == "object" and depth < 3:
        return {key: _example(key, sub, components, depth + 1) for key, sub in schema.get("properties", {}).items()}
    if kind == "array":
        return [_example(name, schema.get("items", {}), components, depth + 1)]
    return {"integer": 1, "number": 1, "boolean": False}.get(kind, f"<{name}>")


def _url(path: str) -> dict[str, Any]:
    raw_path = re.sub(r"\{(\w+)\}", lambda m: "{{" + PATH_VARIABLES.get(m.group(1), m.group(1)) + "}}", path)
    return {"raw": "{{baseUrl}}" + raw_path, "host": ["{{baseUrl}}"], "path": [p for p in raw_path.split("/") if p]}


def _save_tests(path: str, method: str) -> list[dict[str, Any]]:
    """Postman test scripts that store ids/tokens for the next requests."""
    saves = {
        ("post", "/api/v1/auth/login"): ["accessToken=access_token", "refreshToken=refresh_token"],
        ("post", "/api/v1/auth/refresh"): ["accessToken=access_token", "refreshToken=refresh_token"],
        ("post", "/api/v1/wallets"): ["walletId=id"],
        ("post", "/api/v1/beneficiaries"): ["beneficiaryId=id"],
        ("post", "/api/v1/split-rules"): ["ruleId=id"],
        ("post", "/api/v1/splits/run-now"): ["splitId=id"],
    }.get((method, path))
    if not saves:
        return []
    lines = ["const body = pm.response.json();"]
    for pair in saves:
        var, field = pair.split("=")
        lines.append(f"if (body && body.{field}) {{ pm.collectionVariables.set('{var}', body.{field}); }}")
    return [{"listen": "test", "script": {"type": "text/javascript", "exec": lines}}]


def build_collection(schema: dict[str, Any]) -> dict[str, Any]:
    components = schema.get("components", {}).get("schemas", {})
    folders: dict[str, list[dict[str, Any]]] = {}
    for path, operations in schema["paths"].items():
        for method, op in operations.items():
            request: dict[str, Any] = {
                "method": method.upper(),
                "header": [],
                "url": _url(path),
                "description": op.get("description") or op.get("summary") or "",
            }
            if path.startswith(PUBLIC_PATHS):
                request["auth"] = {"type": "noauth"}
            query = [p for p in op.get("parameters", []) if p.get("in") == "query"]
            if query:
                request["url"]["query"] = [
                    {"key": p["name"], "value": str(_example(p["name"], p.get("schema", {}), components)), "disabled": not p.get("required", False)}
                    for p in query
                ]
            body_schema = op.get("requestBody", {}).get("content", {}).get("application/json", {}).get("schema")
            if body_schema:
                request["header"].append({"key": "Content-Type", "value": "application/json"})
                body = BODY_OVERRIDES.get((method, path)) or _example("", body_schema, components)
                request["body"] = {"mode": "raw", "raw": json.dumps(body, indent=2)}
            item = {"name": op.get("summary") or f"{method.upper()} {path}", "request": request}
            tests = _save_tests(path, method)
            if tests:
                item["event"] = tests
            folders.setdefault((op.get("tags") or ["other"])[0], []).append(item)

    variables = ["accessToken", "refreshToken", "walletId", "beneficiaryId", "ruleId", "splitId",
                 "transferId", "txId", "notificationId"]
    return {
        "info": {
            "name": "PaySplit Backend API",
            "description": (
                "Generated from the OpenAPI schema (python -m scripts.export_postman). "
                "Run 'Log in' first; it stores the access token. Amounts are integer kobo."
            ),
            "schema": "https://schema.getpostman.com/json/collection/v2.1.0/collection.json",
        },
        "auth": {"type": "bearer", "bearer": [{"key": "token", "value": "{{accessToken}}", "type": "string"}]},
        "variable": [{"key": "baseUrl", "value": LIVE_BASE_URL}, {"key": "paymentProvider", "value": "paystack"}]
        + [{"key": v, "value": ""} for v in variables],
        "item": [{"name": tag, "item": items} for tag, items in folders.items()],
    }


def export_postman(output_path: Path = Path("docs/postman_collection.json")) -> Path:
    output_path.write_text(json.dumps(build_collection(app.openapi()), indent=2) + "\n", encoding="utf-8")
    return output_path


if __name__ == "__main__":
    print(f"Exported Postman collection to {export_postman()}")
