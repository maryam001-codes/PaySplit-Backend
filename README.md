# PaySplit-Backend

Backend API for automated salary splitting, double-entry ledger, and payouts.

## Local Setup

```bash
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
cp .env.example .env
```

## Run API

```bash
uvicorn app.main:app --reload
```

- Health check: `GET /health`
- OpenAPI docs: `GET /docs`

## Run Tests

```bash
pytest -q --tb=short
```
