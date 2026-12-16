"""Document export rendering (Sprint 35B).

Pure rendering functions — no DB access. All functions take already-loaded
ORM objects (doc, project) and return bytes. The orchestration layer in
documents.py is responsible for DB queries and passing these objects in.

Note: docx / reportlab / python-pptx are heavy libraries. They are imported
lazily inside each export function to avoid loading them at app startup.
This is a performance optimization, not a circular-import workaround.
"""
import logging
import re

from app.models.document import DOCUMENT_TYPE_LABELS

logger = logging.getLogger(__name__)

_TABLE_SEP = re.compile(r"^\s*\|?[\s:|-]+\|?\s*$")

_TOC_NUMBER_RE = re.compile(
    r"^\s*(?:(?:\d{1,2}(?:\.\d{1,2}){0,3})\s*[.、)）]?\s+(?=\S)|[一二三四五六七八九十]{1,4}\s*[.、)）]\s*)"
)

_DEFAULT_BRAND = "#1F4E79"
_HEX_RE = re.compile(r"^#?[0-9A-Fa-f]{6}$")

_bookmark_ids = iter(range(1, 10**6))

_PDF_SYMBOL_MAP = {
    "❌": "×", "✅": "√", "⚠": "!", "⚠️": "!", "🚫": "×", "🔒": "[锁定]",
    "🔓": "[解锁]", "📌": "[置顶]", "🆕": "[新增]", "✔": "√", "✗": "×",
    "▶": ">", "◀": "<",
    # U+2022 has no glyph in the CJK CID font; ● renders reliably.
    "•": "●",
}

# ---------------------------------------------------------------------------
# B2-03 (P1-02): export-time status marker.
#
# A single-file export leaves the system UI, so the file itself must carry the
# two independent status dimensions:
#
#   * 文档核验状态 (verification_status) — whether the document faithfully
#     covers the CURRENT facts. Values: 已核对 / 待核对.
#   * 数据确认状态 (confirmation_status) — whether the underlying project data
#     has been confirmed by the customer. Values: 已确认 / 草案.
#
# They are deliberately separate: verified + 草案 and needs_review + 已确认 are
# both legal combinations. “已核对” must never be presented as “客户已确认”.
#
# These helpers are pure rendering concerns. They read the LIVE DB-backed
# fields (`verification_status`, `missing_facts`) plus the confirmation
# snapshot passed in by the orchestration layer — never the persisted
# `doc.content` — so legacy rows (created before `_inject_doc_status`) get the
# same marker and no DB row is ever rewritten by an export.
# ---------------------------------------------------------------------------
VERIFICATION_LABELS = {
    "verified": "已核对",
    "needs_review": "待核对",
}


def _export_missing_facts(doc, limit: int = 5) -> list[str]:
    """Up to `limit` missing-fact texts from the live doc row.

    Handles both the dict form (`{"fact": ..., "target": ...}`) and legacy
    bare-string entries. Bounded so a header never carries dozens of facts.
    """
    facts: list[str] = []
    for item in getattr(doc, "missing_facts", None) or []:
        if isinstance(item, dict):
            facts.append(str(item.get("fact", "") or ""))
        else:
            facts.append(str(item))
    return [f for f in facts if f][:limit]


def render_export_status(doc, confirmation=None, *, limit_missing: int = 5) -> dict:
    """Export-time status snapshot: verification + confirmation, separate.

    ``verification_status`` is about the document covering the current facts;
    ``confirmation`` is about the underlying project data being
    customer-confirmed. The two are independent and never conflated here.
    """
    status = getattr(doc, "verification_status", None) or "needs_review"
    verified = status == "verified"
    confirmation = confirmation or {}
    return {
        "verification_status": status,
        "verification_label": "已核对" if verified else "待核对",
        "confirmation_status": confirmation.get("status") or "草案",
        "confirmation_detail": confirmation.get("detail") or "",
        "draft": bool(confirmation.get("draft")),
        "needs_review": not verified,
        "missing_facts": _export_missing_facts(doc, limit_missing),
    }


def render_export_status_md(doc, confirmation=None, *, limit_missing: int = 5) -> str:
    """Clean client-facing Markdown header metadata for single-file MD export.

    Internal review findings stay in the workbench UI and ZIP manifest.json;
    exported customer deliverables avoid dumping internal QA warning strings.
    """
    st = render_export_status(doc, confirmation, limit_missing=limit_missing)
    lines: list[str] = []
    if st["confirmation_detail"]:
        lines.append(
            f"> 文档状态：{st['confirmation_status']}（{st['confirmation_detail']}）"
        )
    else:
        lines.append(f"> 文档状态：{st['confirmation_status']}")
    return "\n".join(lines)


_DATA_STATUS_LINE_RE = re.compile(r"^\s*>\s*数据状态[：:]")


def _inject_export_status_block(content: str, block: str) -> str:
    """Insert the export status block after the H1 title, before the body.

    Only the generation-time `> 数据状态：` marker in the HEADER region right
    after the H1 is replaced (B2-03 follow-up): the header region is the run of
    blank lines plus the adjacent header blockquote directly following the H1.
    Once the body begins (any non-blank, non-blockquote line — a `##` section,
    a paragraph, …), every later `> 数据状态：...` line — e.g. a legitimate
    business quote under a section — is preserved verbatim. Pure rendering:
    the DB row's content is untouched.
    """
    text = content or ""
    lines = text.splitlines()
    for h1_idx, ln in enumerate(lines):
        if ln.startswith("# "):
            kept: list[str] = []
            after = h1_idx + 1
            # header region: leading blanks, then the adjacent header blockquote run
            while after < len(lines) and not lines[after].strip():
                kept.append(lines[after])
                after += 1
            while after < len(lines) and lines[after].lstrip().startswith(">"):
                if not _DATA_STATUS_LINE_RE.match(lines[after]):
                    kept.append(lines[after])
                after += 1
            # drop trailing blanks after the header run (re-added by our \n\n)
            while after < len(lines) and not lines[after].strip():
                after += 1
            head = lines[: h1_idx + 1] + kept
            return "\n".join(head) + "\n\n" + block + "\n\n" + "\n".join(lines[after:])
    return block + "\n\n" + text


def parse_md_blocks(content: str) -> list[tuple[str, object]]:
    """Parse markdown into blocks: ('h1'|'h2'|'h3'|'h4', text),
    ('table', {'headers': [...], 'rows': [[...]]}), ('ul', [items]),
    ('ol', [items]), ('code', text), ('quote', text), ('p', text)."""
    blocks: list[tuple[str, object]] = []
    from app.services.proposal_diagram import MARK
    lines = MARK.sub("", content or "").splitlines()
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i].rstrip()
        stripped = line.strip()
        if not stripped:
            i += 1
            continue
        if stripped.startswith("```"):
            code_lines: list[str] = []
            i += 1
            while i < n and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i].rstrip())
                i += 1
            if i < n:
                i += 1
            blocks.append(("code", "\n".join(code_lines)))
            continue
        m = re.match(r"^(#{1,4})\s+(.*)$", stripped)
        if m:
            level = len(m.group(1))
            blocks.append((f"h{level}", m.group(2).strip()))
            i += 1
            continue
        if stripped.startswith("|"):
            # collect table rows; tolerate blank lines inside a table and fold
            # cell-wrap continuations (LLM newline inside a cell) back so the
            # table is not split into fragments
            table_lines = []
            while i < n:
                s = lines[i].strip()
                if s.startswith("|"):
                    table_lines.append(s)
                    i += 1
                    continue
                if not s:
                    j = i + 1
                    while j < n and not lines[j].strip():
                        j += 1
                    if j < n and lines[j].strip().startswith("|"):
                        i = j  # blank line inside the table, skip it
                        continue
                    break
                nxt = lines[i + 1].strip() if i + 1 < n else ""
                sep2 = lines[i + 2].strip() if i + 2 < n else ""
                new_table = nxt.startswith("|") and bool(_TABLE_SEP.match(sep2))
                fold = (
                    not new_table
                    and not s.startswith("#")
                    and not s.startswith("- ")
                    and not s.startswith("* ")
                    and not s.startswith("```")
                    and not re.match(r"^\d+[.)]\s+", s)
                    and (s.endswith("|") or not re.search(r"[。；：.!?]$", s))
                )
                if fold:
                    # bare text line between table rows is a wrapped cell
                    table_lines[-1] = table_lines[-1] + s.rstrip("|")
                    i += 1
                    continue
                break
            blocks.append(("table", _parse_table(table_lines)))
            continue
        if stripped.startswith("- ") or stripped.startswith("* "):
            items = []
            while i < n:
                s = lines[i].strip()
                if s.startswith("- ") or s.startswith("* "):
                    items.append(s[2:].strip())
                    i += 1
                else:
                    break
            blocks.append(("ul", items))
            continue
        if re.match(r"^\d+[.)]\s+", stripped):
            items = []
            while i < n:
                s = lines[i].strip()
                om = re.match(r"^\d+[.)]\s+(.*)$", s)
                if om:
                    items.append(om.group(1).strip())
                    i += 1
                else:
                    break
            blocks.append(("ol", items))
            continue
        if stripped.startswith(">"):
            quote_lines = []
            while i < n and lines[i].strip().startswith(">"):
                quote_lines.append(lines[i].strip().lstrip(">").strip())
                i += 1
            blocks.append(("quote", " ".join(q for q in quote_lines if q)))
            continue
        # plain paragraph (may span multiple lines)
        para_lines = [stripped]
        i += 1
        while i < n:
            s = lines[i].strip()
            if (
                not s
                or s.startswith("#")
                or s.startswith("|")
                or s.startswith("- ")
                or s.startswith("* ")
                or s.startswith(">")
                or s.startswith("```")
                or bool(re.match(r"^\d+[.)]\s+", s))
            ):
                break
            para_lines.append(s)
            i += 1
        blocks.append(("p", "\n".join(para_lines)))
    return blocks


def _parse_table(rows: list[str]) -> dict:
    def cells(row: str) -> list[str]:
        return [c.strip() for c in row.strip().strip("|").split("|")]

    headers = cells(rows[0]) if rows else []
    nc = len(headers)
    data_rows = []
    for row in rows[1:]:
        # skip separator row like | --- | --- |
        if _TABLE_SEP.match(row):
            continue
        cs = cells(row)
        # align ragged rows to the header width; surplus cells fold into the
        # last cell so no content is lost, missing cells pad with blanks
        if len(cs) < nc:
            cs = cs + [""] * (nc - len(cs))
        elif len(cs) > nc:
            cs = cs[: nc - 1] + [" ".join(cs[nc - 1 :])]
        data_rows.append(cs)
    return {"headers": headers, "rows": data_rows}


def _strip_md(text: object) -> str:
    """Strip inline Markdown markers so exports show clean text.

    `parse_md_blocks` yields payloads typed as `object` (str for headings /
    list items, dict for tables); every call site passes a str. Accept
    `object` and coerce defensively so the annotation matches the block
    contract without casting at 12 call sites.
    """
    text = text if isinstance(text, str) else str(text)
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"\*(.+?)\*", r"\1", text)
    text = re.sub(r"`(.+?)`", r"\1", text)
    text = re.sub(r"!\[.*?\]\(.*?\)", "", text)
    text = re.sub(r"\[(.+?)\]\(.*?\)", r"\1", text)
    # LLM output often wraps a sentence across physical lines; a literal \n
    # becomes a hard break in DOCX/PDF and tears paragraphs apart ("断行").
    # Fold it into a single space so paragraphs re-flow naturally.
    text = re.sub(r"\s*\n\s*", " ", text)
    return text.strip()


def _cover_meta(doc, project, doc_type_label: str, confirmation=None) -> list[tuple[str, str]]:
    created = getattr(doc, "created_at", None)
    meta = [
        ("文档类型", doc_type_label),
        ("文档版本", getattr(doc, "version", None) or "1.0"),
        ("项目", project.name if project else "—"),
        ("客户", (project.customer or "—") if project else "—"),
        ("行业", (project.industry or "—") if project else "—"),
        ("生成日期", created.strftime("%Y-%m-%d") if created else ""),
    ]
    if confirmation:
        meta.append(
            (
                "文档状态",
                "草案" if confirmation.get("draft") else "正式交付版",
            )
        )
    meta.append(("密级", "Confidential · 仅供客户内部使用"))
    return meta


def _strip_heading_number(text: str) -> str:
    """Drop a leading manual number ('1. ', '2.1 ') from an LLM-generated
    heading so the TOC can number levels consistently."""
    return _TOC_NUMBER_RE.sub("", text)


def _collect_toc(blocks: list[tuple[str, object]], doc_title: str) -> list[tuple[int, str]]:
    """Collect (level, text) of h2/h3/h4 headings (excluding the H1 title),
    with any manual number stripped, for the TOC.

    LEGACY — re-exported for compatibility (`documents.py`). It deduplicates by
    heading TEXT, which is exactly what made the TOC's numbering drift from the
    body's when a document repeats a heading; never use it to derive anchors.
    Anchor generation goes through `_plan_heading_anchors` + `_toc_entries`.
    """
    toc: list[tuple[int, str]] = []
    seen: set[str] = set()
    for kind, payload in blocks:
        if kind in ("h2", "h3", "h4"):
            text = _strip_md(str(payload)).strip()
            text = _strip_heading_number(text).strip()
            key = text.lower()
            if text and text != doc_title and key not in seen:
                toc.append((2 if kind == "h2" else 3 if kind == "h3" else 4, text))
                seen.add(key)
    return toc


def _toc_numbered(toc: list[tuple[int, str]]) -> list[tuple[int, str, str]]:
    """Assign hierarchical numbers (1 / 1.1 / 1.1.1) to TOC entries."""
    out: list[tuple[int, str, str]] = []
    main = sub = subsub = 0
    for level, text in toc:
        if level == 2:
            main += 1
            sub = subsub = 0
            num = f"{main}"
        elif level == 3:
            if main == 0:
                main = 1
            sub += 1
            subsub = 0
            num = f"{main}.{sub}"
        else:
            if main == 0:
                main = 1
            if sub == 0:
                sub = 1
            subsub += 1
            num = f"{main}.{sub}.{subsub}"
        out.append((level, num, text))
    return out


class _HeadingNumberer:
    """Stateful 1 / 1.1 / 1.1.1 counter shared by TOC and body rendering so
    the two never drift (Sprint 20-D3: 正文标题编号统一)."""

    def __init__(self) -> None:
        self.main = self.sub = self.subsub = 0

    def next(self, level: int) -> str:
        if level == 2:
            self.main += 1
            self.sub = self.subsub = 0
            return f"{self.main}"
        if level == 3:
            if self.main == 0:
                self.main = 1
            self.sub += 1
            self.subsub = 0
            return f"{self.main}.{self.sub}"
        if self.main == 0:
            self.main = 1
        if self.sub == 0:
            self.sub = 1
        self.subsub += 1
        return f"{self.main}.{self.sub}.{self.subsub}"


def _plan_heading_anchors(
    blocks: list[tuple[str, object]],
) -> list[tuple[int, str, str, str]]:
    """Single source of truth for heading numbering and anchor ids (B2-R4).

    Walks the body blocks in document order and assigns EVERY h2/h3/h4 a
    hierarchical number plus the anchor id derived from it — the same tuple the
    body renders. The table of contents is then derived from this plan instead
    of re-numbering a separately collected, text-deduplicated list, so the two
    can no longer drift.

    Returns ``(level, number, text, anchor)`` per heading, in body order. The
    returned anchor ids are unique: the numberer only ever increments, so no
    two headings share a number even when their text is identical.
    """
    plan: list[tuple[int, str, str, str]] = []
    numberer = _HeadingNumberer()
    for kind, payload in blocks:
        if kind not in ("h2", "h3", "h4"):
            continue
        level = 2 if kind == "h2" else 3 if kind == "h3" else 4
        num = numberer.next(level)
        text = _strip_heading_number(_strip_md(payload)).strip()
        plan.append((level, num, text, "sec-" + num.replace(".", "-")))
    return plan


def _toc_entries(
    plan: list[tuple[int, str, str, str]], doc_title: str
) -> list[tuple[int, str, str, str]]:
    """TOC rows derived from the body's own anchor plan (B2-R4).

    Deduplicates by ANCHOR ID — never by heading text. Two headings that share
    the same text are two different body sections with two different anchors,
    so both belong in the TOC; dropping one by text was what left the TOC
    pointing at a section number the body never emitted.
    """
    entries: list[tuple[int, str, str, str]] = []
    seen: set[str] = set()
    for level, _num, text, anchor in plan:
        if not text or text == doc_title:
            continue
        if anchor in seen:
            continue
        seen.add(anchor)
        entries.append((level, _num, text, anchor))
    return entries


def _drop_unresolved_toc_entries(
    entries: list[tuple[int, str, str, str]],
    body_anchors: set[str],
) -> list[tuple[int, str, str, str]]:
    """Keep only TOC entries whose anchor the body actually emits (B2-R4).

    A `<a href="#anchor">` whose `<a name="anchor">` never appears makes
    reportlab raise `ValueError: format not resolved ...` while formatting the
    PDF — i.e. a 500 on the export endpoint. The plan makes that impossible by
    construction; this is the last-line check that keeps it impossible even if
    the TOC and the body are ever changed independently again. Dropped entries
    are logged, never silently swallowed.
    """
    kept: list[tuple[int, str, str, str]] = []
    for entry in entries:
        anchor = entry[3]
        if anchor in body_anchors:
            kept.append(entry)
        else:
            logger.warning(
                "export: dropping TOC entry %r — anchor %s has no matching "
                "body heading (dangling in-document link)",
                entry[2],
                anchor,
            )
    return kept


def _brand_color(project) -> str:
    raw = getattr(project, "brand_color", None) if project else None
    if isinstance(raw, str) and _HEX_RE.match(raw.strip()):
        return "#" + raw.strip().lstrip("#").upper()
    return _DEFAULT_BRAND


def _tint(hex_color: str, ratio: float) -> str:
    """Blend a hex color toward white; ratio 1.0 = unchanged, 0.0 = white."""
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i : i + 2], 16) for i in (0, 2, 4))
    r = int(r + (255 - r) * (1 - ratio))
    g = int(g + (255 - g) * (1 - ratio))
    b = int(b + (255 - b) * (1 - ratio))
    return f"#{r:02X}{g:02X}{b:02X}"


def _revision_rows(doc, generated_label: str | None = None) -> list[tuple[str, str, str]]:
    """(version, date, note) for the 修订记录 appendix."""
    version = getattr(doc, "version", None) or "1.0"
    created = getattr(doc, "created_at", None)
    date_s = created.strftime("%Y-%m-%d") if created else ""
    note = generated_label or ("初版生成" if version in ("1.0", "1") else "依据最新项目数据重新生成")
    return [(version, date_s, note)]


def _running_header_text(doc, doc_type_label: str) -> str:
    """'标题 · 类型' running header; skip the type when the title already
    equals it so 'Solution Proposal · Solution Proposal' never repeats."""
    title = getattr(doc, "title", "") or ""
    if title and title == doc_type_label:
        return title
    return f"{title}　·　{doc_type_label}"


def _set_run_font(run, size: float, bold: bool = False, color=None, east_asia: str = "宋体") -> None:
    """Set font size/bold plus the East-Asian font so Chinese renders as 宋体."""
    from docx.oxml.ns import qn
    from docx.shared import Pt

    run.font.size = Pt(size)
    run.bold = bold
    if color:
        run.font.color.rgb = color
    run.font.name = "Calibri"
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        from docx.oxml import OxmlElement

        rfonts = OxmlElement("w:rFonts")
        rpr.append(rfonts)
    rfonts.set(qn("w:eastAsia"), east_asia)


def _add_page_number(paragraph) -> None:
    """Insert a Word PAGE field so Word/PDF render the current page number."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt

    run = paragraph.add_run()
    fld1 = OxmlElement("w:fldChar")
    fld1.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = "PAGE"
    fld2 = OxmlElement("w:fldChar")
    fld2.set(qn("w:fldCharType"), "end")
    run._r.append(fld1)
    run._r.append(instr)
    run._r.append(fld2)
    run.font.size = Pt(9)


def _add_bookmark(paragraph, name: str) -> None:
    """Wrap the paragraph with a named bookmark (TOC hyperlink target)."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    bid = str(next(_bookmark_ids))
    start = OxmlElement("w:bookmarkStart")
    start.set(qn("w:id"), bid)
    start.set(qn("w:name"), name)
    end = OxmlElement("w:bookmarkEnd")
    end.set(qn("w:id"), bid)
    paragraph._p.insert(0, start)
    paragraph._p.append(end)


def _shade_cell(cell, hex_color: str) -> None:
    """Apply a solid background fill to a table cell."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    tcPr = cell._tc.get_or_add_tcPr()
    shd = tcPr.find(qn("w:shd"))
    if shd is None:
        shd = OxmlElement("w:shd")
        tcPr.append(shd)
    shd.set(qn("w:fill"), hex_color.lstrip("#"))


def _shade_paragraph(paragraph, hex_color: str, height_twips: int = 220) -> None:
    """Solid color band (a shaded empty paragraph)."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    pPr = paragraph._p.get_or_add_pPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:fill"), hex_color.lstrip("#"))
    pPr.append(shd)
    sp = OxmlElement("w:spacing")
    sp.set(qn("w:before"), "0")
    sp.set(qn("w:after"), "0")
    sp.set(qn("w:line"), str(height_twips))
    sp.set(qn("w:lineRule"), "exact")
    pPr.append(sp)


def _add_docx_toc(container, toc_entries: list[tuple[int, str, str, str]], brand: str) -> None:
    """A real Word TOC field (`TOC \\o "1-3" \\h \\z \\u`) with pre-filled,
    clickable result entries. F9 in Word/WPS regenerates page numbers."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt

    def para():
        return container()

    # field begin + instruction
    p1 = para()
    r = p1.add_run()
    f = OxmlElement("w:fldChar")
    f.set(qn("w:fldCharType"), "begin")
    r._r.append(f)
    r2 = p1.add_run()
    it = OxmlElement("w:instrText")
    it.set(qn("xml:space"), "preserve")
    it.text = ' TOC \\o "1-3" \\h \\z \\u '
    r2._r.append(it)
    r3 = p1.add_run()
    f3 = OxmlElement("w:fldChar")
    f3.set(qn("w:fldCharType"), "separate")
    r3._r.append(f3)
    # pre-filled result: clickable entries
    for level, num, heading, anchor in toc_entries:
        p = para()
        p.paragraph_format.left_indent = Pt(0 if level == 2 else 18 if level == 3 else 36)
        p.paragraph_format.space_after = Pt(3)
        p.paragraph_format.line_spacing = 1.4
        hl = OxmlElement("w:hyperlink")
        hl.set(qn("w:anchor"), anchor)
        run = p.add_run(f"{num}.  {heading}")
        _set_run_font(run, 10.5, bold=(level == 2))
        hl.append(run._r)
        p._p.append(hl)
    # field end
    pe = para()
    re_ = pe.add_run()
    fe = OxmlElement("w:fldChar")
    fe.set(qn("w:fldCharType"), "end")
    re_._r.append(fe)


def _setup_docx_styles(wd, brand: str) -> None:
    """Professional Chinese business-document typography for Word/WPS:
    - Normal: 宋体 10.5pt (五号), 1.5 line spacing, justified
    - Headings: 黑体, black, sized 16/14/12.5/11.5pt, space before/after
    - Title: 黑体 18pt centered
    """
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn
    from docx.shared import Pt, RGBColor

    def _set_cn_font(style, name: str) -> None:
        style.font.name = name
        rpr = style.element.get_or_add_rPr()
        rfonts = rpr.find(qn("w:rFonts"))
        if rfonts is None:
            from docx.oxml import OxmlElement

            rfonts = OxmlElement("w:rFonts")
            rpr.append(rfonts)
        rfonts.set(qn("w:ascii"), "Calibri")
        rfonts.set(qn("w:hAnsi"), "Calibri")
        rfonts.set(qn("w:eastAsia"), name)

    black = RGBColor(0x1A, 0x1A, 0x1A)

    normal = wd.styles["Normal"]
    _set_cn_font(normal, "宋体")
    normal.font.size = Pt(10.5)
    normal.font.color.rgb = black
    npf = normal.paragraph_format
    npf.line_spacing = 1.5
    npf.space_before = Pt(0)
    npf.space_after = Pt(0)
    npf.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY

    for name, size in (("Heading 1", 16), ("Heading 2", 14), ("Heading 3", 12.5), ("Heading 4", 11.5)):
        st = wd.styles[name]
        _set_cn_font(st, "黑体")
        st.font.size = Pt(size)
        st.font.bold = True
        st.font.color.rgb = black
        hpf = st.paragraph_format
        hpf.space_before = Pt(16 if name == "Heading 1" else 12)
        hpf.space_after = Pt(6)
        hpf.line_spacing = 1.3
        hpf.alignment = WD_ALIGN_PARAGRAPH.LEFT
        hpf.first_line_indent = Pt(0)
        hpf.keep_with_next = True

    tt = wd.styles["Title"]
    _set_cn_font(tt, "黑体")
    tt.font.size = Pt(18)
    tt.font.bold = True
    tt.font.color.rgb = black
    tpf = tt.paragraph_format
    tpf.alignment = WD_ALIGN_PARAGRAPH.CENTER
    tpf.space_after = Pt(14)
    tpf.line_spacing = 1.4

    lb = wd.styles["List Bullet"]
    _set_cn_font(lb, "宋体")
    lb.font.size = Pt(10.5)
    lb.font.color.rgb = black
    lpf = lb.paragraph_format
    lpf.line_spacing = 1.5
    lpf.space_after = Pt(3)
    lpf.first_line_indent = Pt(0)


def _export_docx(doc, project=None, confirmation=None) -> bytes:
    from io import BytesIO

    from docx import Document as WordDocument
    from docx.enum.section import WD_SECTION
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt, RGBColor

    # project is passed in by the orchestration layer
    doc_type_label = DOCUMENT_TYPE_LABELS.get(
        getattr(doc, "doc_type", None) or "", getattr(doc, "doc_type", None) or ""
    )
    draft = bool(confirmation and confirmation.get("draft"))
    blocks = parse_md_blocks(doc.content)
    heading_plan = _plan_heading_anchors(blocks)
    toc = _drop_unresolved_toc_entries(
        _toc_entries(heading_plan, doc.title),
        {anchor for _, _, _, anchor in heading_plan},
    )

    wd = WordDocument()
    _setup_docx_styles(wd, _DEFAULT_BRAND)  # professional typography baseline

    def _style_section(sec, header_text: str, footer_page: bool) -> None:
        """Independent header/footer per section (no link-to-previous)."""
        sec.header.is_linked_to_previous = False
        sec.footer.is_linked_to_previous = False
        hp = sec.header.paragraphs[0]
        hp.text = ""
        if header_text:
            hr = hp.add_run(header_text)
            _set_run_font(hr, 8, color=RGBColor(0x8A, 0x8A, 0x8A))
            hp.alignment = WD_ALIGN_PARAGRAPH.CENTER
        fp = sec.footer.paragraphs[0]
        fp.text = ""
        if footer_page:
            fr = fp.add_run("Confidential · 草案 · " if draft else "Confidential · ")
            _set_run_font(fr, 8, color=RGBColor(0x8A, 0x8A, 0x8A))
            _add_page_number(fp)
            fp.alignment = WD_ALIGN_PARAGRAPH.CENTER

    def _restart_page_numbering(sec) -> None:
        sectPr = sec._sectPr
        pg = sectPr.find(qn("w:pgNumType"))
        if pg is None:
            pg = OxmlElement("w:pgNumType")
            sectPr.append(pg)
        pg.set(qn("w:start"), "1")

    # section 1 = cover: clean, no header/footer, no page number
    _style_section(wd.sections[0], "", footer_page=False)

    # --- cover page ---
    brand = _brand_color(project)
    band = wd.add_paragraph()
    _shade_paragraph(band, brand, height_twips=300)
    for _ in range(3):
        wd.add_paragraph()
    p = wd.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _set_run_font(p.add_run(project.name if project else "项目方案文档"), 22, bold=True, color=RGBColor.from_string(brand.lstrip("#")), east_asia="黑体")
    p2 = wd.add_paragraph()
    p2.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _set_run_font(p2.add_run(doc.title), 17, bold=True, east_asia="黑体")
    p3 = wd.add_paragraph()
    p3.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p3r = p3.add_run(f"{doc_type_label} · Confidential")
    _set_run_font(p3r, 11, color=RGBColor(0x6B, 0x6B, 0x6B))
    if draft:
        _set_run_font(p3.add_run(" · 草案"), 11, bold=True, color=RGBColor(0xC0, 0x39, 0x2B))
    wd.add_paragraph()
    meta = _cover_meta(doc, project, doc_type_label, confirmation)
    mt = wd.add_table(rows=len(meta), cols=2)
    mt.style = "Table Grid"
    for i, (k, v) in enumerate(meta):
        c0 = mt.rows[i].cells[0]
        c0.text = ""
        _set_run_font(c0.paragraphs[0].add_run(k), 10, bold=True, color=RGBColor(0x33, 0x33, 0x33), east_asia="黑体")
        c0.paragraphs[0].paragraph_format.alignment = WD_ALIGN_PARAGRAPH.LEFT
        _shade_cell(c0, _tint(brand, 0.10))  # light brand tint so dark text stays readable
        c1 = mt.rows[i].cells[1]
        c1.text = ""
        _set_run_font(c1.paragraphs[0].add_run(v), 10)
        c1.paragraphs[0].paragraph_format.alignment = WD_ALIGN_PARAGRAPH.LEFT
    # push the bottom brand band toward the page foot (avoid mid-page band)
    for _ in range(5):
        wd.add_paragraph()
    band2 = wd.add_paragraph()
    _shade_paragraph(band2, brand, height_twips=120)

    # section 2 = front matter (revision record + table of contents): running header, no page number
    sec_toc = wd.add_section(WD_SECTION.NEW_PAGE)
    _style_section(sec_toc, _running_header_text(doc, doc_type_label), footer_page=False)

    # --- revision record (Sprint 20-D1): front matter, right after the cover ---
    wd.add_paragraph()
    wd.add_heading("修订记录", level=1)
    rev_rows = _revision_rows(doc)
    rt = wd.add_table(rows=len(rev_rows) + 1, cols=3)
    rt.style = "Table Grid"
    for j, head in enumerate(["版本", "生成日期", "变更摘要"]):
        c = rt.rows[0].cells[j]
        c.text = ""
        _set_run_font(c.paragraphs[0].add_run(head), 9.5, bold=True, color=RGBColor(0xFF, 0xFF, 0xFF))
        _shade_cell(c, brand)
    for i, (v, d, n) in enumerate(rev_rows, start=1):
        for j, val in enumerate((v, d, n)):
            c = rt.rows[i].cells[j]
            c.text = ""
            _set_run_font(c.paragraphs[0].add_run(val), 9.5)

    # --- table of contents ---
    wd.add_page_break()
    if toc:
        tp = wd.add_paragraph()
        _set_run_font(tp.add_run("目录"), 15, bold=True)
        # toc rows already carry (level, number, text, anchor) from the body's
        # own plan — no second numberer, so no drift.
        _add_docx_toc(lambda: wd.add_paragraph(), toc, brand)

    # section 3 = body: running header + numbered footer restarting at 1
    sec_body = wd.add_section(WD_SECTION.NEW_PAGE)
    _style_section(sec_body, _running_header_text(doc, doc_type_label), footer_page=True)
    _restart_page_numbering(sec_body)

    # Diagram bytes come only from the immutable content snapshot, never URLs.
    if doc.doc_type in ("technical_proposal", "solution_proposal"):
        from app.services.proposal_diagram import images
        from docx.shared import Inches
        pngs = images(doc.content, str(doc.project_id))
        for index, png in enumerate(pngs, 1):
            heading = "总体分层技术架构图" if len(pngs) == 1 else f"总体分层技术架构图 {index}"
            wd.add_heading(heading, level=1)
            from PIL import Image
            with Image.open(BytesIO(png)) as drawing:
                image_width = min(6.2, 8.0 * drawing.width / drawing.height)
            wd.add_picture(BytesIO(png), width=Inches(image_width))
            wd.add_paragraph("图：系统分层技术架构与核心组件需求承接关系（具体部署拓扑及外部接口参数以双方确认为准）。")
            wd.add_page_break()

    def _add_inline_runs(paragraph, raw_text: object, size_pt: float = 10.5) -> None:
        text = raw_text if isinstance(raw_text, str) else str(raw_text)
        text = re.sub(r"!\[.*?\]\(.*?\)", "", text)
        text = re.sub(r"\[(.+?)\]\(.*?\)", r"\1", text)
        text = re.sub(r"\s*\n\s*", " ", text).strip()
        pattern = re.compile(r"(\*\*[^*]+\*\*|`[^`]+`)")
        pos = 0
        for m in pattern.finditer(text):
            if m.start() > pos:
                _set_run_font(paragraph.add_run(text[pos:m.start()]), size_pt)
            tok = m.group(0)
            if tok.startswith("**"):
                _set_run_font(paragraph.add_run(tok[2:-2]), size_pt, bold=True)
            else:
                run = paragraph.add_run(tok[1:-1])
                _set_run_font(run, max(9.0, size_pt - 1.0))
                run.font.name = "Consolas"
            pos = m.end()
        if pos < len(text):
            _set_run_font(paragraph.add_run(text[pos:]), size_pt)

    # --- body ---
    heading_plan_iter = iter(heading_plan)
    for kind, payload in blocks:
        if kind == "h1":
            if _strip_md(payload) == doc.title:
                # body already starts with the H1 as the first real heading
                wd.add_heading(_strip_md(payload), level=0)
            else:
                wd.add_heading(_strip_md(payload), level=1)
        elif kind in ("h2", "h3", "h4"):
            level, num, text, anchor = next(heading_plan_iter)
            h = wd.add_heading(f"{num}. {text}", level=level - 1)
            _add_bookmark(h, anchor)
        elif kind == "ul":
            if not isinstance(payload, list):
                raise ValueError(f"ul block requires list payload, got {type(payload).__name__}")
            for item in payload:
                para = wd.add_paragraph(style="List Bullet")
                _add_inline_runs(para, item, 10.5)
        elif kind == "ol":
            if not isinstance(payload, list):
                raise ValueError(f"ol block requires list payload, got {type(payload).__name__}")
            for item in payload:
                para = wd.add_paragraph(style="List Number")
                _add_inline_runs(para, item, 10.5)
        elif kind == "code":
            code_text = payload if isinstance(payload, str) else str(payload)
            code_tbl = wd.add_table(rows=1, cols=1)
            cell = code_tbl.rows[0].cells[0]
            _shade_cell(cell, "F3F4F6")
            cell.text = ""
            cp = cell.paragraphs[0]
            cp.paragraph_format.line_spacing = 1.15
            run = cp.add_run(code_text)
            _set_run_font(run, 9.0)
            run.font.name = "Consolas"
        elif kind == "quote":
            p = wd.add_paragraph()
            _add_inline_runs(p, payload, 10.0)
            pf = p.paragraph_format
            pf.left_indent = Pt(18)
            pf.space_after = Pt(4)
            pf.line_spacing = 1.4
        elif kind == "table":
            if not isinstance(payload, dict):
                raise ValueError(f"table block requires dict payload, got {type(payload).__name__}")
            table = wd.add_table(rows=1, cols=max(1, len(payload["headers"])))
            table.style = "Light Grid Accent 1"
            table.autofit = True
            hdr = table.rows[0].cells
            for j, h in enumerate(payload["headers"]):
                hdr[j].text = ""
                _set_run_font(
                    hdr[j].paragraphs[0].add_run(_strip_md(h)), 9.5, bold=True,
                    color=RGBColor(0xFF, 0xFF, 0xFF), east_asia="黑体",
                )
                hdr[j].paragraphs[0].paragraph_format.line_spacing = 1.15
                _shade_cell(hdr[j], brand)
            for row in payload["rows"]:
                cells = table.add_row().cells
                for j in range(len(payload["headers"])):
                    cells[j].text = ""
                    _set_run_font(
                        cells[j].paragraphs[0].add_run(_strip_md(row[j]) if j < len(row) else ""), 9.5
                    )
                    cells[j].paragraphs[0].paragraph_format.line_spacing = 1.15
                    cells[j].paragraphs[0].paragraph_format.alignment = WD_ALIGN_PARAGRAPH.LEFT
        elif kind == "p":
            p = wd.add_paragraph()
            _add_inline_runs(p, payload, 10.5)
            # Chinese body convention: 2-char first-line indent + relaxed leading
            pf = p.paragraph_format
            pf.first_line_indent = Pt(21)  # 2 × 10.5pt
            pf.space_after = Pt(4)
            pf.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
            pf.line_spacing = 1.5

    # --- revision record now lives in the front matter (after cover, before TOC) ---
    buffer = BytesIO()
    wd.save(buffer)
    return buffer.getvalue()


def _pdf_safe(text: str) -> str:
    """R05: STSong-Light has no emoji glyphs; map known symbols and drop
    non-BMP chars so exports never render a wrong/garbled glyph."""
    t = text or ""
    for k, v in _PDF_SYMBOL_MAP.items():
        t = t.replace(k, v)
    return "".join(ch for ch in t if ord(ch) < 0x10000)


def _pdf_escape(text: str) -> str:
    """Escape XML special characters (&, <, >) before passing prose to ReportLab Paragraph."""
    from xml.sax.saxutils import escape

    return escape(_pdf_safe(text))


def _table_widths(headers, avail: float) -> list[float]:
    lens = [max(len(_strip_md(h)), 6) for h in headers]
    total = sum(lens) or 1
    widths = [max(30.0, avail * ln / total) for ln in lens]
    s = sum(widths)
    if s > avail:
        widths = [w * avail / s for w in widths]
    return widths


# reportlab's Frame keeps 6pt of padding on every side by default, so the margin
# box a template reports (`doc_pdf.width` / `.height`) is 12pt wider and taller
# than the space a flowable may actually occupy. Sizing tables from the margin
# box made every table 12pt wider than its frame; reportlab swallows that by
# default (`allowTableBoundsErrors`), so it never failed loudly — the right edge
# just ran into the margin. The height side is worse: a table row taller than
# the frame cannot be laid out at all (RC4-B1 BLOCKER-01).
_FRAME_PADDING = 6


def _frame_size(width: float, height: float) -> tuple[float, float]:
    """Usable (width, height) inside a reportlab frame of that margin box."""
    return width - 2 * _FRAME_PADDING, height - 2 * _FRAME_PADDING


def _measure_row_heights(
    data: list, col_widths: list, avail_w: float, avail_h: float
) -> list[float]:
    """Per-row heights reportlab will use for `data` (index 0 = header row).

    Best-effort: returns `[]` if measurement itself raises, so the caller can
    degrade instead of letting `build()` raise `LayoutError` once it is already
    half-way through the document.
    """
    from reportlab.platypus import Table

    try:
        probe = Table(data, colWidths=col_widths)
        probe.wrap(avail_w, avail_h)
        return [float(h) for h in (probe._rowHeights or [])]
    except Exception:  # noqa: BLE001 — measurement is advisory, never fatal
        return []


def _register_pdf_cn_font() -> None:
    """Register the CJK font used across the PDF (Windows + Linux Docker Noto CJK)."""
    import os

    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.pdfbase.ttfonts import TTFont

    candidates = (
        (r"C:\Windows\Fonts\simsun.ttc", 0),
        (r"C:\Windows\Fonts\msyh.ttc", 0),
        ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", 0),
        ("/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc", 0),
        ("/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc", 0),
        ("/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc", 0),
        ("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc", 0),
    )
    for cand, idx in candidates:
        if os.path.exists(cand):
            try:
                pdfmetrics.registerFont(
                    TTFont("STSong-Light", cand, subfontIndex=idx)
                )
                return
            except Exception:
                continue
    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))


def _export_pdf(doc, project=None, confirmation=None) -> bytes:
    from io import BytesIO

    from reportlab.lib import colors
    from reportlab.lib.enums import TA_JUSTIFY
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.pdfgen import canvas as pdf_canvas
    from reportlab.platypus import (
        KeepTogether,
        PageBreak,
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )

    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    _register_pdf_cn_font()
    # project is passed in by the orchestration layer
    doc_type = getattr(doc, "doc_type", None) or ""
    doc_type_label = DOCUMENT_TYPE_LABELS.get(doc_type, doc_type)
    draft = bool(confirmation and confirmation.get("draft"))
    confidential_footer = "Confidential · 草案" if draft else "Confidential"
    blocks = parse_md_blocks(doc.content)
    # B2-R4: one numbering plan for BOTH the TOC and the body. Every anchor the
    # TOC links to is an anchor this plan makes the body emit — a document with
    # duplicate heading texts can no longer produce a dangling link (which made
    # reportlab raise and the endpoint answer 500).
    heading_plan = _plan_heading_anchors(blocks)
    toc = _drop_unresolved_toc_entries(
        _toc_entries(heading_plan, doc.title),
        {anchor for _, _, _, anchor in heading_plan},
    )

    buffer = BytesIO()

    class NumberedCanvas(pdf_canvas.Canvas):
        """Canvas that counts pages so the footer can show 第 X 页 / 共 Y 页."""

        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._saved = []

        def showPage(self):
            self._saved.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            total = len(self._saved)
            for state in self._saved:
                self.__dict__.update(state)
                self._draw_deco(total)
                super().showPage()
            super().save()

        def _draw_deco(self, total: int) -> None:
            self.saveState()
            self.setFont("STSong-Light", 8)
            self.setFillColor(colors.HexColor("#8A8A8A"))
            page_no = self._pageNumber
            front = 2 + (1 if toc else 0)  # cover + revision [+ toc], not counted
            if page_no <= 1:
                # cover page: no running header/footer
                self.restoreState()
                return
            # header
            self.drawCentredString(A4[0] / 2, A4[1] - 12 * mm, _pdf_safe(doc.title))
            self.setStrokeColor(colors.HexColor("#D0D0D0"))
            self.setLineWidth(0.4)
            self.line(18 * mm, A4[1] - 14 * mm, A4[0] - 18 * mm, A4[1] - 14 * mm)
            if page_no <= front:
                # TOC page: header + confidentiality only, no page number
                self.drawString(18 * mm, 10 * mm, confidential_footer)
                self.restoreState()
                return
            # footer — body page numbers restart after cover + toc
            display = page_no - front
            total_body = max(total - front, 1)
            self.drawCentredString(
                A4[0] / 2, 10 * mm, f"第 {display} 页 / 共 {total_body} 页"
            )
            self.drawString(18 * mm, 10 * mm, "Confidential")
            self.restoreState()

    doc_pdf = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=18 * mm,
        leftMargin=18 * mm,
        topMargin=24 * mm,
        bottomMargin=20 * mm,
        title=doc.title,
        author=project.name if project else "SolutionPilot",
    )
    brand = _brand_color(project)
    brand_hex = brand
    # Space a flowable may actually occupy on a page — the margin box minus the
    # frame's own padding. Tables must be sized to this, not to doc_pdf.width.
    avail_w, avail_h = _frame_size(doc_pdf.width, doc_pdf.height)
    styles = {
        "cover_title": ParagraphStyle(
            "cover_title", fontName="STSong-Light", fontSize=26, leading=34,
            alignment=1, spaceAfter=10, textColor=colors.HexColor(brand_hex),
        ),
        "cover_sub": ParagraphStyle(
            "cover_sub", fontName="STSong-Light", fontSize=14, leading=20,
            alignment=1, textColor=colors.HexColor("#6B6B6B"), spaceAfter=24,
        ),
        "cover_meta_key": ParagraphStyle(
            "cover_meta_key", fontName="STSong-Light", fontSize=10, leading=16,
            textColor=colors.HexColor("#444444"),
        ),
        "cover_meta_val": ParagraphStyle(
            "cover_meta_val", fontName="STSong-Light", fontSize=10, leading=16,
        ),
        "toc_title": ParagraphStyle(
            "toc_title", fontName="STSong-Light", fontSize=16, leading=24, spaceAfter=14,
        ),
        "toc_item": ParagraphStyle(
            "toc_item", fontName="STSong-Light", fontSize=11, leading=22, leftIndent=6,
        ),
        "title": ParagraphStyle(
            "title", fontName="STSong-Light", fontSize=15, leading=22,
            spaceAfter=10, alignment=TA_JUSTIFY,  # single-line doc title; multi-line stays readable
        ),
        "h1": ParagraphStyle(
            "h1", fontName="STSong-Light", fontSize=13.5, leading=20,
            spaceBefore=14, spaceAfter=6,
        ),
        "h2": ParagraphStyle(
            "h2", fontName="STSong-Light", fontSize=12, leading=18,
            spaceBefore=10, spaceAfter=5,
        ),
        "body": ParagraphStyle(
            "body", fontName="STSong-Light", fontSize=10.5, leading=17,
            spaceAfter=4, alignment=TA_JUSTIFY,
        ),
        "cell": ParagraphStyle(
            "cell", fontName="STSong-Light", fontSize=9.5, leading=13.5,
            alignment=TA_JUSTIFY,
        ),
    }
    # CJK wrapping: without it reportlab's default Latin word-wrap tears
    # mixed words apart (e.g. "P1" + "阶段", "GPU" + "资源", "合" + "规") and
    # leaves short ragged lines. CJK mode breaks at characters/space naturally.
    for _s in styles.values():
        _s.wordWrap = "CJK"
        _s.splitLongWords = 0
    body_p = ParagraphStyle(
        "body_p", parent=styles["body"], firstLineIndent=21  # 2-char Chinese indent
    )
    story: list = []

    # --- cover page ---
    story.append(
        Table(
            [[""]],
            colWidths=[doc_pdf.width],
            rowHeights=[3 * mm],
        )
    )
    story[-1].setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(brand_hex)),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            ]
        )
    )
    story.append(Spacer(1, 30 * mm))
    story.append(Paragraph(_pdf_safe(project.name if project else "项目方案文档"), styles["cover_title"]))
    story.append(Paragraph(_pdf_safe(doc.title), styles["cover_title"]))
    _cover_sub = f"{doc_type_label} · Confidential"
    if draft:
        _cover_sub += " · 草案"
    story.append(Paragraph(_pdf_safe(_cover_sub), styles["cover_sub"]))
    meta = _cover_meta(doc, project, doc_type_label, confirmation)
    mt_data = [
        [
            Paragraph(_pdf_safe(k), styles["cover_meta_key"]),
            Paragraph(_pdf_safe(v), styles["cover_meta_val"]),
        ]
        for k, v in meta
    ]
    mt = Table(mt_data, colWidths=[34 * mm, doc_pdf.width - 34 * mm])
    mt.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#C9C9C9")),
                ("BACKGROUND", (0, 0), (0, -1), colors.HexColor(_tint(brand_hex, 0.10))),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    story.append(mt)
    story.append(Spacer(1, 8 * mm))
    story.append(
        Table(
            [[""]],
            colWidths=[doc_pdf.width],
            rowHeights=[2 * mm],
        )
    )
    story[-1].setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(brand_hex)),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            ]
        )
    )
    story.append(PageBreak())

    # --- revision record (Sprint 20-D1): front matter, right after the cover ---
    story.append(Paragraph(_pdf_safe("修订记录"), styles["toc_title"]))
    rev_data = [[Paragraph(_pdf_safe(h), styles["cover_meta_key"]) for h in ["版本", "生成日期", "变更摘要"]]]
    rev_data += [
        [
            Paragraph(_pdf_safe(v), styles["cell"]),
            Paragraph(_pdf_safe(d), styles["cell"]),
            Paragraph(_pdf_safe(n), styles["cell"]),
        ]
        for v, d, n in _revision_rows(doc)
    ]
    rev_t = Table(rev_data, colWidths=[24 * mm, 38 * mm, avail_w - 62 * mm])
    rev_t.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(brand_hex)),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#9AA7B8")),
                ("FONTNAME", (0, 0), (-1, -1), "STSong-Light"),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    story.append(rev_t)
    story.append(PageBreak())

    # --- table of contents ---
    if toc:
        story.append(Paragraph("目录", styles["toc_title"]))
        link_style = ParagraphStyle(
            "toc_link", parent=styles["toc_item"], textColor=colors.HexColor(brand_hex),
        )
        for level, num, text, anchor in toc:
            st = link_style
            if level > 2:
                st = ParagraphStyle(
                    f"toc_l{level}", parent=link_style, leftIndent=6 + (level - 2) * 12
                )
            story.append(
                Paragraph(
                    _pdf_safe(f'<a href="#{anchor}" color="{brand_hex}">{num}.　{text}</a>'),
                    st,
                )
            )
        story.append(PageBreak())

    # --- architecture diagrams in PDF (matching DOCX) ---
    if doc_type in ("technical_proposal", "solution_proposal"):
        from PIL import Image as PILImage
        from reportlab.platypus import Image as RLImage
        from app.services.proposal_diagram import images

        for index, png in enumerate(images(doc.content, str(doc.project_id)), 1):
            with PILImage.open(BytesIO(png)) as drawing:
                ratio = drawing.height / max(drawing.width, 1)
            img_w = min(avail_w, 165 * mm)
            img_h = img_w * ratio
            max_h = avail_h - 60
            if img_h > max_h and max_h > 40:
                img_h = max_h
                img_w = img_h / max(ratio, 0.01)
            story.append(Paragraph(_pdf_escape(f"总体逻辑架构图 {index}"), styles["h1"]))
            story.append(RLImage(BytesIO(png), width=img_w, height=img_h))
            story.append(Spacer(1, 6))
            story.append(Paragraph(_pdf_escape("图示表达系统组件与需求对应关系；集成范围及部署待确认事项以正文为准。"), styles["cell"]))
            story.append(PageBreak())

    # --- body ---
    pending_heading: list = []
    heading_plan_iter = iter(heading_plan)

    def flush(block) -> None:
        nonlocal pending_heading
        if pending_heading:
            # F04: heading binds to the first following block; never nest
            story.append(KeepTogether(pending_heading + [block]))
            pending_heading = []
        else:
            story.append(block)

    for kind, payload in blocks:
        if kind == "h1":
            if _strip_md(payload) != doc.title:
                flush(
                    Paragraph(_pdf_escape(_strip_md(payload)), styles["title"])
                )
        elif kind in ("h2", "h3", "h4"):
            if pending_heading:
                story.extend(pending_heading)
                pending_heading = []
            level, num, text, anchor = next(heading_plan_iter)
            style = styles["h1"] if level == 2 else styles["h2"]
            pending_heading = [
                Paragraph(
                    f'<a name="{anchor}"/>{_pdf_escape(f"{num}. {text}")}',
                    style,
                )
            ]
        elif kind == "ul":
            if not isinstance(payload, list):
                raise ValueError(f"ul block requires list payload, got {type(payload).__name__}")
            bullet_style = ParagraphStyle(
                "bullet", parent=styles["body"],
                leftIndent=14, firstLineIndent=-14,
                bulletFontName="STSong-Light",
            )
            items = [
                Paragraph(
                    _pdf_escape(_strip_md(item)), bullet_style, bulletText="● "
                )
                for item in payload
            ]
            if items:
                flush(items[0])
                story.extend(items[1:])
        elif kind == "ol":
            if not isinstance(payload, list):
                raise ValueError(f"ol block requires list payload, got {type(payload).__name__}")
            ol_style = ParagraphStyle(
                "ol_item", parent=styles["body"],
                leftIndent=18, firstLineIndent=-18,
            )
            items = [
                Paragraph(
                    _pdf_escape(f"{idx}. {_strip_md(item)}"), ol_style
                )
                for idx, item in enumerate(payload, 1)
            ]
            if items:
                flush(items[0])
                story.extend(items[1:])
        elif kind == "code":
            code_text = payload if isinstance(payload, str) else str(payload)
            code_style = ParagraphStyle(
                "code_block", parent=styles["cell"],
                backColor=colors.HexColor("#F3F4F6"),
                borderColor=colors.HexColor("#D1D5DB"),
                borderWidth=0.5,
                borderPadding=6,
                leftIndent=6,
                rightIndent=6,
                spaceBefore=4,
                spaceAfter=6,
            )
            formatted_code = _pdf_escape(code_text).replace("\n", "<br/>").replace(" ", "&nbsp;")
            flush(Paragraph(formatted_code, code_style))
        elif kind == "quote":
            quote_style = ParagraphStyle(
                "quote_block", parent=styles["body"],
                leftIndent=14,
                textColor=colors.HexColor("#4B5563"),
                spaceAfter=4,
            )
            flush(Paragraph(_pdf_escape(_strip_md(payload)), quote_style))
        elif kind == "table":
            if not isinstance(payload, dict):
                raise ValueError(f"table block requires dict payload, got {type(payload).__name__}")
            headers = payload["headers"]
            raw_rows = payload["rows"]
            head_style = ParagraphStyle(
                "hdr", parent=styles["cell"], textColor=colors.white
            )
            head_paras = [
                Paragraph(_pdf_escape(_strip_md(c)), head_style) for c in headers
            ]
            body_rows = [
                [
                    Paragraph(
                        _pdf_escape(_strip_md(row[j])) if j < len(row) else "",
                        styles["cell"],
                    )
                    for j in range(len(headers))
                ]
                for row in raw_rows
            ]
            table_style = TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(brand_hex)),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#9AA7B8")),
                    ("FONTNAME", (0, 0), (-1, -1), "STSong-Light"),
                    ("FONTSIZE", (0, 0), (-1, -1), 9),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 4),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ]
            )
            col_widths = _table_widths(headers, avail_w)

            def as_table(rows: list) -> Table:
                t = Table([head_paras] + rows, repeatRows=1, colWidths=col_widths)
                t.setStyle(table_style)
                return t

            if body_rows:
                heights = _measure_row_heights(
                    [head_paras] + body_rows, col_widths, avail_w, avail_h
                )
                if heights:
                    header_h = heights[0]
                    oversized = {
                        i
                        for i, h in enumerate(heights[1:])
                        if h + header_h > avail_h
                    }
                else:
                    oversized = set(range(len(body_rows)))
                if not oversized:
                    flush(as_table(body_rows))
                else:
                    degraded_style = ParagraphStyle(
                        "table_degraded", parent=styles["cell"], spaceAfter=2
                    )
                    pending_rows: list = []
                    for i, row_paras in enumerate(body_rows):
                        if i not in oversized:
                            pending_rows.append(row_paras)
                            continue
                        if pending_rows:
                            flush(as_table(pending_rows))
                            pending_rows = []
                        raw = raw_rows[i]
                        for j, header in enumerate(headers):
                            text = _strip_md(raw[j]) if j < len(raw) else ""
                            if not str(text).strip():
                                continue
                            label = _strip_md(header)
                            flush(
                                Paragraph(
                                    f"<b>{_pdf_escape(label)}：</b>{_pdf_escape(str(text))}" if label else _pdf_escape(str(text)),
                                    degraded_style,
                                )
                            )
                    if pending_rows:
                        flush(as_table(pending_rows))
        elif kind == "p":
            flush(
                Paragraph(_pdf_escape(_strip_md(payload)), body_p)
            )
    if pending_heading:
        story.extend(pending_heading)

    # --- revision record now lives in the front matter (after cover, before TOC) ---
    doc_pdf.build(story, canvasmaker=NumberedCanvas)
    return buffer.getvalue()


def _split_para(text: str, size: int) -> list[str]:
    """Split an over-long paragraph into readable chunks without truncation
    (R04: key trailing conditions must survive)."""
    if len(text) <= size:
        return [text]
    parts: list[str] = []
    cur = ""
    for seg in re.split(r"(?<=[。；！？])", text):
        if cur and len(cur) + len(seg) > size:
            parts.append(cur)
            cur = seg
        else:
            cur += seg
    if cur:
        parts.append(cur)
    return parts or [text]


def _export_pptx(doc, confirmation=None) -> bytes:
    """Deck from a presentation outline.

    R04: no content loss — long paragraphs keep their full text (wrapped),
    bullet lists split onto continuation slides instead of being overwritten,
    h4 headings and full table cells are preserved."""
    from io import BytesIO

    from pptx import Presentation
    from pptx.util import Pt, Inches

    prs = Presentation()
    title_slide = prs.slides.add_slide(prs.slide_layouts[0])
    title_slide.shapes.title.text = doc.title
    draft = bool(confirmation and confirmation.get("draft"))
    needs_review = (
        getattr(doc, "verification_status", None) or "needs_review"
    ) != "verified"
    if title_slide.placeholders and len(title_slide.placeholders) > 1:
        # B2-03: both status dimensions, never collapsed into a vague
        # "Draft / Final" — 草案 vs 待核对 mean different things.
        parts = ["SolutionPilot Document Export"]
        parts.append("草案" if draft else "已确认")
        parts.append("待核对" if needs_review else "已核对")
        title_slide.placeholders[1].text = " · ".join(parts)

    blocks = parse_md_blocks(doc.content)
    current_title = "要点"
    pending_bullets: list[str] = []

    def add_slide(title_text: str):
        slide = prs.slides.add_slide(prs.slide_layouts[1])
        if slide.shapes.title:
            slide.shapes.title.text = title_text[:200]
        return slide

    def write_body(slide, lines: list[str]) -> None:
        if len(slide.placeholders) > 1:
            tf = slide.placeholders[1].text_frame
        else:
            box = slide.shapes.add_textbox(Inches(0.4), Inches(1.3), Inches(9.2), Inches(5.0))
            tf = box.text_frame
            tf.word_wrap = True
        if not lines:
            return
        tf.text = lines[0]
        for line in lines[1:]:
            p = tf.add_paragraph()
            p.text = line
            p.level = 1
        for p in tf.paragraphs:
            p.font.size = Pt(13)

    def flush_bullets():
        nonlocal pending_bullets
        if not pending_bullets:
            return
        chunks = [
            pending_bullets[i:i + 5] for i in range(0, len(pending_bullets), 5)
        ]
        pending_bullets = []
        for idx, chunk in enumerate(chunks):
            title_text = current_title if idx == 0 else f"{current_title}（续）"
            write_body(add_slide(title_text), chunk)

    for kind, payload in blocks:
        if kind in ("h1", "h2", "h3", "h4"):
            if kind == "h1" and _strip_md(payload) == doc.title:
                continue
            flush_bullets()
            current_title = _strip_md(payload)
        elif kind == "ul":
            if not isinstance(payload, list):
                raise ValueError(f"ul block requires list payload, got {type(payload).__name__}")
            pending_bullets.extend(_strip_md(x) for x in payload)
            if len(pending_bullets) >= 5:
                flush_bullets()
        elif kind == "table":
            if not isinstance(payload, dict):
                raise ValueError(f"table block requires dict payload, got {type(payload).__name__}")
            flush_bullets()
            slide = prs.slides.add_slide(prs.slide_layouts[5])
            if slide.shapes.title:
                slide.shapes.title.text = f"{current_title} · 数据表"
            rows = payload["rows"]
            if rows:
                table_shape = slide.shapes.add_table(
                    rows=len(rows) + 1, cols=max(1, len(payload["headers"])),
                    left=Inches(0.4), top=Inches(1.2), width=Inches(9.2),
                    height=Inches(0.4 * (len(rows) + 1)),
                ).table
                for j, h in enumerate(payload["headers"]):
                    table_shape.cell(0, j).text = _strip_md(h)
                for ri, row in enumerate(rows, start=1):
                    for j in range(len(payload["headers"])):
                        table_shape.cell(ri, j).text = (
                            _strip_md(row[j]) if j < len(row) else ""
                        )
        elif kind == "p":
            text = _strip_md(payload)
            if len(text) <= 90:
                pending_bullets.append(text)
                if len(pending_bullets) >= 5:
                    flush_bullets()
            else:
                flush_bullets()
                chunks = _split_para(text, 240)
                for idx, chunk in enumerate(chunks):
                    title_text = current_title if idx == 0 else f"{current_title}（续）"
                    write_body(add_slide(title_text), [chunk])
    flush_bullets()

    buffer = BytesIO()
    prs.save(buffer)
    return buffer.getvalue()


