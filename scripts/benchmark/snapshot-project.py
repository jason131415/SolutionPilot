#!/usr/bin/env python3
"""RC4-B Product Benchmark — read-only project artifact snapshot.

Collects EVIDENCE for a real-project benchmark run by fetching a project's
artifacts from a running SolutionPilot API using **GET requests only**.

This script NEVER sends POST/PUT/PATCH/DELETE. It cannot generate, modify,
recompute or delete anything. It is intentionally limited to stdlib so it can
run anywhere without installing dependencies.

Auth:
  Provide a read-only API token (a viewer-role account is recommended) via:
      SP_API_TOKEN=...   (sent as `Authorization: Bearer <token>`)

Usage:
  python scripts/benchmark/snapshot-project.py \
      --base-url http://localhost:8000/api/v1 \
      --project-id <uuid> \
      --out benchmark/records/B1-001/snapshot.json

  SP_API_TOKEN=xxx python scripts/benchmark/snapshot-project.py \
      --base-url https://host/api/v1 --project-id <uuid> --out snapshot.json

The output is a single JSON bundle containing the server responses plus fetch
metadata. Endpoints that 404 (artifact not yet generated) are recorded as
{"_missing": true} instead of failing the whole snapshot.

Exit codes:
  0  snapshot written
  1  configuration / connectivity / auth error
  2  server returned an unexpected error for an endpoint that should exist
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any

# GET-only allow-list. Anything not listed here is never requested.
# Values are URL paths relative to /projects/{project_id} unless they start
# with the project id placeholder already.
PROJECT_RELATIVE_ENDPOINTS: list[tuple[str, str]] = [
    ("project", ""),
    ("inputs", "/inputs"),
    ("requirements", "/requirements"),
    ("clarifications", "/clarifications"),
    ("risks", "/risks"),
    ("solution", "/solution"),
    ("components", "/components"),
    ("ai_design", "/ai-design"),
    ("reviews", "/reviews"),
    ("poc", "/poc"),
    ("delivery", "/delivery"),
    ("delivery_board", "/delivery/board"),
    ("cost_estimate", "/delivery/cost-estimate"),
    ("documents", "/documents"),
    ("consistency", "/consistency"),
]

DOCUMENT_CONTENT_KEY = "document_content"
HTTP_METHOD = "GET"  # hard-coded; this tool must never mutate.


def fetch(url: str, token: str, timeout: float) -> tuple[int, Any]:
    req = urllib.request.Request(url=url, method=HTTP_METHOD)
    req.add_header("Accept", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 (user-supplied host)
            body = resp.read().decode("utf-8")
            return resp.status, json.loads(body) if body.strip() else None
    except urllib.error.HTTPError as exc:
        try:
            detail = json.loads(exc.read().decode("utf-8"))
        except Exception:  # noqa: BLE001 - keep raw error if not JSON
            detail = {"_http_error": exc.reason}
        return exc.code, detail
    except urllib.error.URLError as exc:
        raise SystemExit(f"[FAIL] cannot reach {url}: {exc.reason}") from exc


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base-url", required=True, help="API v1 base, e.g. http://localhost:8000/api/v1")
    parser.add_argument("--project-id", required=True)
    parser.add_argument("--out", required=True, help="output JSON file path")
    parser.add_argument("--include-document-content", action="store_true",
                        help="also fetch full content of every document version (GET /documents/{id})")
    parser.add_argument("--timeout", type=float, default=30.0)
    args = parser.parse_args()

    token = os.environ.get("SP_API_TOKEN", "")
    if not token:
        print("[WARN] SP_API_TOKEN not set — continuing only if the API allows anonymous reads", file=sys.stderr)

    base = args.base_url.rstrip("/")
    project_root = f"{base}/projects/{args.project_id}"

    bundle: dict[str, Any] = {
        "_meta": {
            "tool": "scripts/benchmark/snapshot-project.py",
            "method": HTTP_METHOD,
            "mutating": False,
            "fetched_at_utc": datetime.now(timezone.utc).isoformat(),
            "base_url": base,
            "project_id": args.project_id,
        },
        "artifacts": {},
    }

    unexpected: list[str] = []
    for key, suffix in PROJECT_RELATIVE_ENDPOINTS:
        url = project_root + suffix
        status, payload = fetch(url, token, args.timeout)
        if status == 200:
            bundle["artifacts"][key] = payload
        elif status in (404, 409):
            # 404 = artifact not generated yet; 409 = e.g. consistency cannot recompute (irrelevant, GET only)
            bundle["artifacts"][key] = {"_missing": True, "_status": status}
        else:
            bundle["artifacts"][key] = {"_error": True, "_status": status, "detail": payload}
            unexpected.append(f"{key}: HTTP {status}")

    # Optionally fetch full document bodies (still GET-only) for traceability /
    # human-edit-ratio evidence.
    if args.include_document_content:
        docs = bundle["artifacts"].get("documents")
        if isinstance(docs, list):
            contents = []
            for doc in docs:
                doc_id = doc.get("id") if isinstance(doc, dict) else None
                if not doc_id:
                    continue
                status, payload = fetch(f"{project_root}/documents/{doc_id}", token, args.timeout)
                contents.append({"id": doc_id, "doc_type": doc.get("doc_type"),
                                 "status": status, "body": payload if status == 200 else {"_missing": True}})
            bundle["artifacts"][DOCUMENT_CONTENT_KEY] = contents

    if unexpected:
        for item in unexpected:
            print(f"[WARN] unexpected response for {item}", file=sys.stderr)

    out_dir = os.path.dirname(os.path.abspath(args.out))
    os.makedirs(out_dir, exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(bundle, fh, ensure_ascii=False, indent=2)

    present = [k for k, v in bundle["artifacts"].items()
               if not (isinstance(v, dict) and v.get("_missing"))]
    print(f"[PASS] snapshot written: {args.out}")
    print(f"       endpoints with data: {len(present)}/{len(PROJECT_RELATIVE_ENDPOINTS)}")
    print("       " + ", ".join(sorted(present)))
    return 0 if not unexpected else 2


if __name__ == "__main__":
    raise SystemExit(main())
