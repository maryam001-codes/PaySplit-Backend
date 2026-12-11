"""Export the FastAPI OpenAPI schema to docs/openapi.json.

Run: python -m scripts.export_openapi
"""

import json
from pathlib import Path

from app.main import app


def export_openapi(output_path: Path = Path("docs/openapi.json")) -> Path:
    schema = app.openapi()
    output_path.write_text(json.dumps(schema, indent=2) + "\n", encoding="utf-8")
    return output_path


if __name__ == "__main__":
    path = export_openapi()
    print(f"Exported OpenAPI schema to {path}")
