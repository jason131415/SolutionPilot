"""Sprint 32 — core mainline end-to-end regression (CLAUDE.md §6).

Why this file exists
--------------------
Sprint 21 added authentication and silently broke document export; nobody
noticed until Sprint 29, because every Sprint's acceptance only exercised the
features that Sprint had added. §6 therefore makes this chain a standing
requirement:

    建项目 → 上传输入 → 生成需求 → 生成方案 → 生成文档
           → 导出 4 种格式 → 下载交付包

**Any change to a cross-cutting concern must run this file.** Cross-cutting
means: auth, authorization, rate limiting, the request wrapper, the DB session,
exception handling, request parsing, build config. Sprint 31 (request
encapsulation, auth wiring, CI) and Sprint 32 (upload handling, request body
parsing) are both in that category.

It runs with no LLM configured, so every generator takes its rule-engine
fallback path — that is the point: it must pass in a bare environment, not only
where an API key happens to be set.
"""
from __future__ import annotations

import io
import uuid
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

API = "/api/v1"
FIXTURES = Path(__file__).resolve().parent / "fixtures"

# Every format the export endpoint advertises (spec §11.3).
EXPORT_FORMATS = ("md", "docx", "pdf", "pptx")

# A magic number per format. Asserting on these rather than on "non-empty"
# catches the failure mode where an export returns 200 with an HTML error page
# or a JSON blob in its body.
_MAGIC = {
    "pdf": b"%PDF-",
    "docx": b"PK\x03\x04",
    "pptx": b"PK\x03\x04",
}


def _project(client: TestClient) -> str:
    resp = client.post(
        f"{API}/projects",
        json={
            "name": f"Mainline-{uuid.uuid4().hex[:8]}",
            "customer": "Acme Corp",
            "industry": "Manufacturing",
            "background": "Mainline regression fixture",
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def test_mainline_project_to_deliverable_package(client: TestClient) -> None:
    """The full §6 chain, in order, on one project."""
    pid = _project(client)
    try:
        # ---- 2. upload an input ------------------------------------------------
        with (FIXTURES / "sample.txt").open("rb") as handle:
            uploaded = client.post(
                f"{API}/projects/{pid}/inputs/files",
                files={"file": ("sample.txt", handle, "text/plain")},
                data={"source": "customer"},
            )
        assert uploaded.status_code == 201, uploaded.text
        assert uploaded.json()["type"] == "txt"

        # ---- 3+4. requirements -> solution (the pipeline runs with no LLM) -----
        from app.services import jobs as jobs_service

        submitted = client.post(f"{API}/projects/{pid}/workflow/run")
        assert submitted.status_code == 202, submitted.text
        job_id = submitted.json()["job_id"]
        jobs_service._execute_job(job_id)
        job = client.get(f"{API}/projects/{pid}/jobs/{job_id}").json()
        assert job["status"] == "completed", job
        run = job["result"]
        assert run["overall"] == "completed", run
        for step in ("requirement", "solution"):
            assert step in run["steps"], f"{step} step missing from the pipeline run"

        requirements = client.get(f"{API}/projects/{pid}/requirements")
        assert requirements.status_code == 200
        assert requirements.json(), "the requirement step produced nothing"

        # ---- 5. documents ------------------------------------------------------
        # Delivery plan first: several document types read from it, and without
        # one the generator would skip them rather than fail loudly.
        delivery = client.post(f"{API}/projects/{pid}/delivery/generate")
        assert delivery.status_code in (200, 201), delivery.text

        generated = []
        for doc_type in ("requirement_analysis", "solution_proposal", "poc_proposal"):
            resp = client.post(
                f"{API}/projects/{pid}/documents/generate",
                json={"doc_type": doc_type},
            )
            assert resp.status_code == 201, f"{doc_type}: {resp.text}"
            generated.append(resp.json())
        assert len(generated) == 3

        # ---- 6. export all four formats ---------------------------------------
        for doc in generated:
            for fmt in EXPORT_FORMATS:
                exported = client.get(
                    f"{API}/projects/{pid}/documents/{doc['id']}/export",
                    params={"format": fmt},
                )
                assert exported.status_code == 200, (
                    f"{doc['doc_type']}/{fmt} export failed: {exported.text[:200]}"
                )
                body = exported.content
                assert body, f"{doc['doc_type']}/{fmt} returned an empty body"
                magic = _MAGIC.get(fmt)
                if magic is not None:
                    assert body.startswith(magic), (
                        f"{doc['doc_type']}/{fmt} is not a {fmt} file: "
                        f"starts with {body[:8]!r}"
                    )
                    # A PDF/DOCX/PPTX carrying a real document cannot be tiny;
                    # this catches a "valid header + empty payload" stub.
                    assert len(body) > 512, (
                        f"{doc['doc_type']}/{fmt} is suspiciously small "
                        f"({len(body)} bytes)"
                    )
                else:  # markdown
                    assert b"#" in body[:2000], "markdown export has no heading"

        # ---- 7. deliverable package -------------------------------------------
        package = client.get(f"{API}/projects/{pid}/documents/package")
        assert package.status_code == 200, package.text
        assert package.content.startswith(b"PK\x03\x04"), "package is not a zip"
        with zipfile.ZipFile(io.BytesIO(package.content)) as archive:
            names = archive.namelist()
            assert names, "package zip is empty"
            assert any(n.endswith(".md") for n in names), names
    finally:
        client.delete(f"{API}/projects/{pid}")


def test_mainline_requires_authentication_at_every_step() -> None:
    """The chain must be closed to anonymous callers end to end.

    Sprint 21 broke export by adding auth; this is the guard against the
    *opposite* mistake — a mainline route quietly losing its auth dependency.
    """
    from app.main import app

    anon = TestClient(app)
    fake_id = str(uuid.uuid4())
    checks = [
        ("POST", f"{API}/projects", None),
        ("POST", f"{API}/projects/{fake_id}/inputs/files", None),
        ("POST", f"{API}/projects/{fake_id}/workflow/run", None),
        ("POST", f"{API}/projects/{fake_id}/documents/generate", None),
        ("GET", f"{API}/projects/{fake_id}/documents/package", None),
        ("GET", f"{API}/projects/{fake_id}/documents/{fake_id}/export", None),
    ]
    for method, url, payload in checks:
        resp = anon.request(method, url, json=payload)
        assert resp.status_code == 401, f"{method} {url} -> {resp.status_code}"
