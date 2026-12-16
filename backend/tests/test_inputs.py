import asyncio
import io
import uuid
from pathlib import Path

import pytest
from docx import Document
from fastapi import HTTPException
from fastapi.testclient import TestClient
from starlette.datastructures import UploadFile as StarletteUploadFile

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def _make_project(client: TestClient) -> str:
    resp = client.post(
        "/api/v1/projects", json={"name": f"InputTest-{uuid.uuid4().hex[:8]}"}
    )
    assert resp.status_code == 201
    return resp.json()["id"]


def _make_docx_bytes() -> bytes:
    buf = io.BytesIO()
    doc = Document()
    doc.add_paragraph("First paragraph of the docx.")
    doc.add_paragraph("Second paragraph with 权限控制.")
    table = doc.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "Key"
    table.cell(0, 1).text = "Value"
    doc.save(buf)
    return buf.getvalue()


def test_create_text_input(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        resp = client.post(
            f"/api/v1/projects/{pid}/inputs",
            json={
                "title": "Initial meeting notes",
                "content": "客户希望建立企业级 AI 知识助手，5000 员工。",
                "source": "meeting",
            },
        )
        assert resp.status_code == 201
        body = resp.json()
        assert body["type"] == "text"
        assert body["title"] == "Initial meeting notes"
        assert body["source"] == "meeting"
        assert body["project_id"] == pid
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_create_text_input_project_not_found(client: TestClient) -> None:
    resp = client.post(
        f"/api/v1/projects/{uuid.uuid4()}/inputs",
        json={"title": "x", "content": "y"},
    )
    assert resp.status_code == 404


def test_list_inputs_newest_first(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        first = client.post(
            f"/api/v1/projects/{pid}/inputs",
            json={"title": "First", "content": "one"},
        ).json()
        second = client.post(
            f"/api/v1/projects/{pid}/inputs",
            json={"title": "Second", "content": "two"},
        ).json()
        resp = client.get(f"/api/v1/projects/{pid}/inputs")
        assert resp.status_code == 200
        titles = [i["title"] for i in resp.json()]
        assert titles.index(second["title"]) < titles.index(first["title"])
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_upload_txt(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        with (FIXTURES / "sample.txt").open("rb") as f:
            resp = client.post(
                f"/api/v1/projects/{pid}/inputs/files",
                files={"file": ("sample.txt", f, "text/plain")},
                data={"source": "customer"},
            )
        assert resp.status_code == 201
        body = resp.json()
        assert body["type"] == "txt"
        assert body["file_name"] == "sample.txt"
        assert "5000" in body["content"]
        assert "私有化部署" in body["content"]
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_upload_markdown(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        with (FIXTURES / "sample.md").open("rb") as f:
            resp = client.post(
                f"/api/v1/projects/{pid}/inputs/files",
                files={"file": ("sample.md", f, "text/markdown")},
            )
        assert resp.status_code == 201
        body = resp.json()
        assert body["type"] == "markdown"
        assert "数据不出域" in body["content"]
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_upload_docx(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        data = _make_docx_bytes()
        resp = client.post(
            f"/api/v1/projects/{pid}/inputs/files",
            files={"file": ("requirements.docx", data, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        )
        assert resp.status_code == 201
        body = resp.json()
        assert body["type"] == "docx"
        assert "First paragraph" in body["content"]
        assert "权限控制" in body["content"]
        # table cell content is also extracted
        assert "Value" in body["content"]
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_upload_pdf(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        with (FIXTURES / "minimal.pdf").open("rb") as f:
            resp = client.post(
                f"/api/v1/projects/{pid}/inputs/files",
                files={"file": ("minimal.pdf", f, "application/pdf")},
            )
        assert resp.status_code == 201
        body = resp.json()
        assert body["type"] == "pdf"
        assert "Hello SolutionPilot" in body["content"]
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_upload_unsupported_type(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        resp = client.post(
            f"/api/v1/projects/{pid}/inputs/files",
            files={"file": ("virus.exe", b"MZ", "application/octet-stream")},
        )
        assert resp.status_code == 415
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_get_and_delete_input(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        created = client.post(
            f"/api/v1/projects/{pid}/inputs",
            json={"title": "To delete", "content": "temp"},
        ).json()
        iid = created["id"]

        resp = client.get(f"/api/v1/projects/{pid}/inputs/{iid}")
        assert resp.status_code == 200
        assert resp.json()["id"] == iid

        resp = client.delete(f"/api/v1/projects/{pid}/inputs/{iid}")
        assert resp.status_code == 204

        resp = client.get(f"/api/v1/projects/{pid}/inputs/{iid}")
        assert resp.status_code == 404
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_get_input_wrong_project(client: TestClient) -> None:
    pid_a = _make_project(client)
    pid_b = _make_project(client)
    try:
        created = client.post(
            f"/api/v1/projects/{pid_a}/inputs",
            json={"title": "A", "content": "a"},
        ).json()
        resp = client.get(f"/api/v1/projects/{pid_b}/inputs/{created['id']}")
        assert resp.status_code == 404
    finally:
        client.delete(f"/api/v1/projects/{pid_a}")
        client.delete(f"/api/v1/projects/{pid_b}")


# ---- Sprint 32: content sniffing ---------------------------------------------


def test_upload_rejects_pdf_without_pdf_magic(client: TestClient) -> None:
    """A file merely *named* .pdf must not reach pypdf.

    The extension is attacker-controlled; pypdf 5.x's 41 advisories are mostly
    crafted-PDF resource exhaustion, so the parser must only ever see real PDFs.
    """
    pid = _make_project(client)
    try:
        resp = client.post(
            f"/api/v1/projects/{pid}/inputs/files",
            files={"file": ("payload.pdf", b"#!/bin/sh\necho not a pdf\n", "application/pdf")},
        )
        assert resp.status_code == 415, resp.text
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_upload_rejects_docx_that_is_not_a_zip(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        resp = client.post(
            f"/api/v1/projects/{pid}/inputs/files",
            files={"file": ("payload.docx", b"plain text pretending to be ooxml", "application/octet-stream")},
        )
        assert resp.status_code == 415, resp.text
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_upload_accepts_real_fixtures(client: TestClient) -> None:
    """Control group: the sniffing must not reject genuine files."""
    pid = _make_project(client)
    try:
        with (FIXTURES / "minimal.pdf").open("rb") as f:
            pdf = client.post(
                f"/api/v1/projects/{pid}/inputs/files",
                files={"file": ("minimal.pdf", f, "application/pdf")},
            )
        assert pdf.status_code == 201, pdf.text
        docx = client.post(
            f"/api/v1/projects/{pid}/inputs/files",
            files={"file": ("real.docx", _make_docx_bytes(), "application/octet-stream")},
        )
        assert docx.status_code == 201, docx.text
    finally:
        client.delete(f"/api/v1/projects/{pid}")


# ---- Sprint 32: chunked read guard -------------------------------------------


def _upload_file(data: bytes, name: str = "f.txt") -> StarletteUploadFile:
    return StarletteUploadFile(file=io.BytesIO(data), filename=name)


def test_read_capped_returns_the_whole_body_when_within_limit() -> None:
    from app.api.routes.inputs import _read_capped

    payload = b"x" * 5_000
    got = asyncio.run(_read_capped(_upload_file(payload), 20_000))
    assert got == payload


def test_read_capped_aborts_once_past_the_limit() -> None:
    """The guard must fire while draining, not after the whole body is in RAM."""
    from app.api.routes.inputs import _read_capped

    with pytest.raises(HTTPException) as excinfo:
        asyncio.run(_read_capped(_upload_file(b"x" * 10_000), 1_000))
    assert excinfo.value.status_code == 413
    assert "limit" in excinfo.value.detail.lower()


# ---- Sprint 51: docx 解压守卫的 413 不得被吞成 422（WorkBuddy 独立验收发现 G）----


def _make_docx_bomb_bytes() -> bytes:
    """合法 docx + 追加高压缩比大文件：解压后 >20MB，压缩后仍远小于上传上限。"""
    import zipfile

    buf = io.BytesIO(_make_docx_bytes())
    with zipfile.ZipFile(buf, "a", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("pad.bin", b"\x00" * (25 * 1024 * 1024))
    data = buf.getvalue()
    assert len(data) < 1 * 1024 * 1024  # 压缩后必须远小于 20MB 上传上限，确保命中的是解压守卫
    return data


def test_upload_docx_zip_bomb_gets_413_not_422(client: TestClient) -> None:
    pid = _make_project(client)
    try:
        resp = client.post(
            f"/api/v1/projects/{pid}/inputs/files",
            files={
                "file": (
                    "bomb.docx",
                    _make_docx_bomb_bytes(),
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
        )
        assert resp.status_code == 413
        assert "解压" in resp.json()["detail"]
    finally:
        client.delete(f"/api/v1/projects/{pid}")


def test_upload_docx_normal_still_accepted(client: TestClient) -> None:
    """对照组：正常 docx 不受新增 HTTPException 透传影响。"""
    pid = _make_project(client)
    try:
        resp = client.post(
            f"/api/v1/projects/{pid}/inputs/files",
            files={
                "file": (
                    "normal.docx",
                    _make_docx_bytes(),
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
        )
        assert resp.status_code == 201
    finally:
        client.delete(f"/api/v1/projects/{pid}")
