"""Write the API's OpenAPI document for the frontend's generated types (plan 6.2).

    python scripts/export_openapi.py            # writes ../frontend/openapi.json
    python scripts/export_openapi.py --check    # exit 1 if that file is out of date

The frontend turns the file into ``src/types/api.gen.ts`` with ``npm run gen:types``. Run both after
changing a request or response model, and commit the two files with the change. CI runs ``--check``.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.main import app  # noqa: E402

TARGET = BACKEND.parent / "frontend" / "openapi.json"


def render() -> str:
    spec = app.openapi()
    # Settings that differ between machines must not make the file differ.
    spec["info"] = {"title": "VinUni HRA API", "version": spec["info"].get("version", "0")}
    return json.dumps(spec, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="fail if the committed file is out of date")
    args = parser.parse_args()
    content = render()
    if args.check:
        current = TARGET.read_text(encoding="utf-8") if TARGET.exists() else ""
        if current.replace("\r\n", "\n") != content:
            print(f"{TARGET} is out of date: run `python scripts/export_openapi.py` and `npm run gen:types`.")
            return 1
        print("openapi.json is up to date")
        return 0
    TARGET.write_text(content, encoding="utf-8", newline="\n")
    print(f"wrote {TARGET} ({len(content)} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
