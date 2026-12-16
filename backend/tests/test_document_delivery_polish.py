# -*- coding: utf-8 -*-
"""Sprint 20-D delivery polish: interactive TOC, unified heading numbering,
branded covers/tables, version + revision appendix."""

import io
import zipfile
from datetime import datetime, timezone
from types import SimpleNamespace

from app.services.documents import _export_docx, _export_pdf

CONTENT = """# Demo Solution
## 1. 第一决策
说明段落。
## 2. 策略
### 模型策略
子级说明
### RAG 策略
更多说明
## 3. 决策依据
| 方案 | 结论 |
| --- | --- |
| A | 通过 |
"""


def _doc(version: str = "1.0", brand: str = "#0B5CAB"):
    return (
        SimpleNamespace(
            title="Demo Solution",
            doc_type="technical_proposal",
            content=CONTENT,
            version=version,
            project_id="demo",
            created_at=datetime(2026, 9, 10, tzinfo=timezone.utc),
        ),
        SimpleNamespace(
            name="Demo 项目", customer="Acme", industry="制造",
            brand_color=brand,
        ),
    )


def _docx_xml(doc, project) -> str:
    with zipfile.ZipFile(io.BytesIO(_export_docx(doc, project))) as z:
        return z.read("word/document.xml").decode("utf-8")


def test_docx_toc_field_with_clickable_entries():
    doc, project = _doc()
    xml = _docx_xml(doc, project)
    assert 'TOC \\o "1-3" \\h \\z \\u' in xml
    # one hyperlink per TOC entry (3 h2 + 2 h3)
    assert xml.count("<w:hyperlink") == 5
    # every heading carries a bookmark used as the link target
    assert xml.count("<w:bookmarkStart") == 5


def test_docx_body_headings_numbered_consistent_with_toc():
    from docx import Document

    doc, project = _doc()
    d = Document(io.BytesIO(_export_docx(doc, project)))
    body_paras = [p.text.strip() for p in d.paragraphs]
    # body headings get the same 1 / 1.1 numbering as the TOC
    assert "1. 第一决策" in body_paras
    assert "2.1. 模型策略" in body_paras
    assert "2.2. RAG 策略" in body_paras
    assert "3. 决策依据" in body_paras
    # and no manual-source-number duplication remains
    assert "2.1. 1 模型策略" not in body_paras


def test_docx_revision_appendix_and_cover_version():
    from docx import Document

    doc, project = _doc(version="1.3")
    d = Document(io.BytesIO(_export_docx(doc, project)))
    paras = [p.text for p in d.paragraphs]
    assert "修订记录" in "\n".join(paras)
    table_text = "\n".join(
        c.text for t in d.tables for row in t.rows for c in row.cells
    )
    assert "1.3" in table_text  # cover meta + revision rows
    assert "文档版本" in table_text


def test_docx_brand_color_rendered():
    doc, project = _doc(brand="#123456")
    xml = _docx_xml(doc, project)
    assert xml.count("123456") >= 3  # cover band + table headers + revision header
    assert "1F4E79" not in xml  # default is not used when branded


def test_docx_meta_key_cells_use_light_tint():
    """Cover meta key column must be a light brand tint, not dark (readable)."""
    doc, project = _doc(brand="#0B5CAB")
    xml = _docx_xml(doc, project)
    # tint(#0B5CAB, 0.10) = #E6EEF6; dark tint would be ~ #0B5CAB-ish
    assert "E6EEF6" in xml


def test_heading_number_strips_chinese_manual_numbers():
    """LLM titles like '一、技术选型' / '2.1 设计原则' must not double-number."""
    from app.services.documents import _strip_heading_number

    assert _strip_heading_number("一、技术选型") == "技术选型"
    assert _strip_heading_number("1. AI 能力决策") == "AI 能力决策"
    assert _strip_heading_number("2.1 模型策略") == "模型策略"  # no delimiter → still stripped
    assert _strip_heading_number("2026 年规划") == "2026 年规划"  # multi-digit year not a number
    assert _strip_heading_number("安全与权限设计") == "安全与权限设计"


def test_pdf_toc_links_revision_and_numbered_headings():
    from pypdf import PdfReader

    doc, project = _doc()
    r = PdfReader(io.BytesIO(_export_pdf(doc, project)))
    # page 0 = cover, page 1 = revision record, page 2 = TOC (front matter)
    assert "修订记录" in (r.pages[1].extract_text() or "")
    toc_txt = (r.pages[2].extract_text() or "").replace("\n", " | ")
    assert "2.1. 模型策略" in toc_txt
    assert "3. 决策依据" in toc_txt
    links = [
        a.get_object()
        for a in (r.pages[2].get("/Annots") or [])
        if a.get_object().get("/Subtype") == "/Link"
    ]
    # one clickable entry per TOC heading, resolved to a page destination
    assert len(links) >= 3
    dests = [link.get("/Dest") for link in links]
    assert all(isinstance(d, list) and d[0].get_object() for d in dests)


def test_pdf_cover_uses_brand_accent():
    import zlib

    from pypdf import PdfReader

    doc, project = _doc(brand="#0B5CAB")
    r = PdfReader(io.BytesIO(_export_pdf(doc, project)))
    raw = r.pages[0].get_contents().get_data()
    if raw[:2] == b"\x78":
        raw = zlib.decompress(raw)
    # #0B5CAB (11,92,171)/255 embedded as the cover accent fill
    assert b".043137 .360784 .670588 rg" in raw
