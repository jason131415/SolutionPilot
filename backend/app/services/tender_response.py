"""Tender Response Index (B2-04 / RC4 Exit Review P1-04).

Deterministic, audit-able mapping between customer-source marked clauses
(★ 关键技术要求 / ▲ 重要技术要求) and structured Requirements plus the
proof materials the customer explicitly asks the bidder to provide.

Design invariants (see docs/B2-04-Tender-Response-Mapping-Report.md):

1. **Clause-first, not requirement-first.** The index is built by scanning the
   CustomerInput text for every ★ / ▲ (and optionally △) clause, THEN mapping
   Requirements onto those clauses. A requirement the Requirement Agent missed
   therefore cannot hide a marked clause — the clause stays visible as
   "未映射" and the quality gate flags it.

2. **Marker is source truth.** The ★ / ▲ marker comes from the customer
   material only. It is never derived from `Requirement.priority` (P0 ⇒ ★ is
   forbidden) and never re-inferred by the LLM.

3. **Trust boundary.** A Requirement is mapped to a clause only when
   `requirement.source_id == customer_input.id` AND the requirement's
   `source_quote` (whitespace-normalized, to absorb PDF hard wraps) is
   contained in EXACTLY ONE numbered clause of that source, taking the FULL
   clause set (marked AND unmarked) into account — never just the ★ / ▲
   entries. Uniquely locating a quote in an UNMARKED clause never upgrades it
   into ★ / ▲; a quote that appears in both a marked and an unmarked clause
   (or in several clauses) is ambiguous and stays unmapped — never guessed.

4. **Proof material is customer-required, not vendor-provided.** Only
   materials the client explicitly asks for are extracted (承诺函 / 截图 /
   证书 / 报告 / 证明 / …). The index never claims a material has been
   provided; "已提供 / 材料齐全" is out of scope for this service.

5. **Deterministic injection.** The matrix is rendered and injected after
   document generation (LLM and template paths alike), idempotently, for the
   three deliverable document types. Ordinary projects without ★ / ▲ are a
   no-op.

6. **Fail visible.** A marked clause with no anchored Requirement enters the
   matrix as "未映射" and makes the document `needs_review` — it is never
   silently skipped.

7. **Entry identity is source_id + clause_ref + marker.** The matrix carries a
   来源 (source title) column and every detail heading carries a stable
   per-entry token (`#<n>` in deterministic render order), so two inputs (or
   two abnormal clauses in one input) sharing the same marker/ref never
   cross-match during quality checks; the row check is count-based per entry
   identity so a deleted row can never be satisfied by a twin row.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# ---------------------------------------------------------------------------
# Markers
# ---------------------------------------------------------------------------
# △ is recognized at PARSER level as auxiliary ("基础要求") information; the
# B2-04 PASS gate only requires ★ / ▲ to close end-to-end. △ clauses are
# therefore NOT indexed into the tender matrix and never become a
# delivery-quality obligation.
MARKERS = ("★", "▲", "△")
KEY_MARKERS = ("★", "▲")
_MARKER_ORDER = {"★": 0, "▲": 1, "△": 2}

# Candidate legend meanings per marker, tried in order. The FIRST candidate
# whose text appears right after an explicit DEFINITION of the marker is used;
# only then may the label claim 关键/重要. Otherwise the neutral "★要求" /
# "▲要求" is used — a bare symbol must not be inflated into a meaning the
# material never stated.
#
# A legend only exists when the material states an explicit definition
# relationship, e.g. "★号为关键技术要求" / "加注“▲”号的为重要技术要求".
# Business text such as "1.1★关键能力" or "2.1▲重要功能" is NOT a legend.
_MARKER_MEANING_CANDIDATES = {
    "★": ("关键技术要求", "关键要求"),
    "▲": ("重要技术要求", "重要要求"),
}
_DEFINITION_VERBS = (
    "定义为", "标识为", "表示为", "是指", "即为", "指的是",
    "表示", "标识", "定义", "属于", "意为", "代表", "指",
    "为", "是",
)
_LEGEND_MEANING_WINDOW = 12

# ---------------------------------------------------------------------------
# Clause parsing
# ---------------------------------------------------------------------------
# Clause reference forms seen in real procurement material (PDF extraction
# included): "1.3.1★", "1.3.2▲", "1.4.★", "2.2.1.▲", "3.1.▲", full-width dots
# "2．2．1▲" and 顿号/中文句点 styles "4、", "4.".
_CLAUSE_REF = r"\d{1,2}(?:[.．]\d{1,3})+[.．]?|\d{1,2}[.．、]"
# Any numbered clause at a line start (mirrors requirement_agent's chunker so
# both systems agree on where clauses begin).
_LINE_CLAUSE_RE = re.compile(rf"(?m)^[ \t]*(?:{_CLAUSE_REF})")
# A marked clause anywhere in the text (not only line starts): a clause ref
# IMMEDIATELY followed by ★ / ▲ / △. The marker is distinctive enough that a
# mid-line occurrence is still a clause start.
_MARKED_ANYWHERE_RE = re.compile(rf"(?<!\d)(?:{_CLAUSE_REF})[ \t]*[★▲△]")
# A numbered clause that follows a sentence end on the SAME line ("…。1.2 …").
# This is what keeps PDF-flattened text safe: an unmarked clause that was
# pushed onto the same line as the previous marked clause is still a boundary,
# so it cannot be swallowed into the marked body (GAP G). Clause-aware: the
# number must FOLLOW a sentence terminator, which is why bare version numbers
# / amounts / dates / IPs in running text ("版本 2.1", "金额 249.5 万",
# "地址 10.1.1.2") are not treated as clauses.
_SENTENCE_CLAUSE_RE = re.compile(
    rf"[。；;！？!?][ \t]*(?P<ref>{_CLAUSE_REF})"
)
# Head of a clause segment: ref + OPTIONAL marker at the very beginning (after
# the whitespace normalization performed on the segment).
_REF_HEAD_RE = re.compile(rf"^(?:{_CLAUSE_REF})[ \t]*(?P<marker>[★▲△])?")
# Head of a MARKED clause segment only (ref + marker required).
_HEAD_RE = re.compile(rf"^(?:{_CLAUSE_REF})[ \t]*([★▲△])")
_REF_RE = re.compile(rf"^(?:{_CLAUSE_REF})")

# ---------------------------------------------------------------------------
# Proof-material extraction
# ---------------------------------------------------------------------------
# Ordered longest-first so a position is attributed to the most specific
# keyword (软件著作权证书 wins over 证书; 社保缴纳证明 over 证明).
_PROOF_KEYWORDS = (
    "软件著作权证书",
    "著作权证书",
    "社保缴纳证明",
    "缴纳证明",
    "认证证明",
    "证书复印件",
    "检测报告",
    "测评报告",
    "测试报告",
    "验收报告",
    "承诺函",
    "保密协议",
    "纸质原件",
    "资质证书",
    "证明材料",
    "截图",
    "证明",
    "证书",
    "报告",
    "原件",
    "简历",
    "名单",
)
# A proof keyword only counts inside a sentence that asks the bidder to
# provide/hand over something — "详见采购需求报告" must not be read as a
# deliverable requirement.
_PROVISION_VERBS = (
    "提供", "提交", "出具", "递交", "出示", "加盖", "盖章",
    "签订", "签署", "交付",
)
# A bare keyword immediately followed by one of these characters is a
# co-reference to previously listed items ("截图均加盖投标人公章") and is not
# counted as a new material.
_COREF_SUFFIX = "均都应须也并又"

# ---------------------------------------------------------------------------
# Document integration
# ---------------------------------------------------------------------------
TENDER_RESPONSE_HEADING = "## ★ / ▲ 技术要求逐条应答对照"
TENDER_DOC_TYPES = (
    "requirement_analysis",
    "solution_proposal",
    "technical_proposal",
)
_NO_PROOF_TEXT = "原文未单独指定证明材料"
_DISCLAIMER = (
    "本表用于建立采购条款、结构化需求与证明材料要求之间的追溯关系。"
    "“Requirement 已映射”不代表投标人已经满足该要求，也不代表相应承诺函、"
    "截图、证书、报告等材料已经提供。投标符合性与材料完备性仍需人工确认。"
)


@dataclass
class TenderResponseEntry:
    """One marked clause of one customer input, with its mappings.

    ``clause_ref`` is the exact reference as it appears in the source
    (including a trailing dot when the source wrote one, e.g. "1.4.").
    """

    source_id: str
    source_title: str
    clause_ref: str
    marker: str
    marker_label: str
    summary: str
    body: str  # whitespace-normalized full clause text (PDF wraps absorbed)
    proof_phrases: list[str] = field(default_factory=list)
    proof_keywords: list[str] = field(default_factory=list)
    proof_short: list[str] = field(default_factory=list)
    proof_original: list[str] = field(default_factory=list)
    mapped_requirement_codes: list[str] = field(default_factory=list)

    @property
    def body_compact(self) -> str:
        return _compact(self.body)

    @property
    def is_mapped(self) -> bool:
        return bool(self.mapped_requirement_codes)


@dataclass
class TenderResponseIndex:
    """Full deterministic index for one project's customer inputs.

    ``entries`` only ever contains ★ / ▲ clauses (the B2-04 PASS gate scope).
    △ is recognized by the parser as auxiliary evidence but never enters the
    index, the rendered matrix, or the quality gate.

    ``clauses_by_source`` is the FULL numbered-clause set (marked AND
    unmarked) per source id — the trust-boundary surface source_quote
    uniqueness is judged against (GAP F). It is internal provenance and is
    never rendered or exposed to the document.
    """

    entries: list[TenderResponseEntry] = field(default_factory=list)
    legend: dict[str, str] = field(default_factory=dict)
    clauses_by_source: dict[str, list[tuple[str, str | None, str]]] = field(
        default_factory=dict, repr=False
    )

    @property
    def has_key_markers(self) -> bool:
        """True when at least one ★ / ▲ clause exists in the customer inputs."""
        return any(e.marker in KEY_MARKERS for e in self.entries)

    @property
    def is_noop(self) -> bool:
        """No ★ / ▲ clauses at all → ordinary project, no section."""
        return not self.has_key_markers


def _compact(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def _normalize_ws(text: str) -> str:
    """Collapse PDF hard wraps / extra spacing into single spaces."""
    return re.sub(r"\s+", " ", text or "").strip()


def _detect_marker_legend(text: str) -> dict[str, str]:
    """Find the material's own DEFINITION of ★ / ▲, e.g. "★号为关键技术要求".

    A legend exists only when an explicit definition relationship is stated:
    the marker (optionally quoted / spaced / PDF-wrapped, optionally preceded
    by 加注/标注, optionally followed by 号/的) is immediately followed by a
    definition verb (为/是/表示/标识/定义/属于/指/…), then the meaning.
    Business text such as "1.1★关键能力" or "2.1▲重要功能" contains no
    definition verb and therefore establishes NO legend — the label stays
    neutral (★要求 / ▲要求).
    """
    legend: dict[str, str] = {}
    verbs = "|".join(re.escape(v) for v in _DEFINITION_VERBS)
    for marker, candidates in _MARKER_MEANING_CANDIDATES.items():
        for meaning in candidates:
            pattern = (
                r"(?:加注|标注)?[\s\"'“”‘’]*"
                + re.escape(marker)
                + r"[\s\"'“”‘’]*(?:号)?[\s\"'“”‘’]*(?:的)?"
                + r"(?:" + verbs + r")"
                + r"[^。\n]{0,%d}?" % _LEGEND_MEANING_WINDOW
                + re.escape(meaning)
            )
            if re.search(pattern, text):
                legend[marker] = meaning
                break
    return legend


def marker_label(marker: str, legend: dict[str, str]) -> str:
    """Label for the matrix 标记 column.

    Legend-backed when the material defines it (★ 关键技术要求), otherwise a
    neutral, claim-free label (★要求).
    """
    meaning = legend.get(marker)
    if meaning:
        return f"{marker} {meaning}"
    return f"{marker}要求"


def parse_numbered_clauses(content: str) -> list[tuple[str, str | None, str]]:
    """Split a customer input into ALL numbered clauses: (clause_ref, marker, body).

    ``marker`` is ``None`` for an unmarked clause; ★ / ▲ / △ are carried as
    parser-level facts. Boundaries are:

    - every numbered clause at a line start;
    - every numbered clause IMMEDIATELY followed by a marker (★ / ▲ / △)
      anywhere in the text;
    - every numbered clause that follows a sentence terminator on the same
      line ("…。1.2 …") — this keeps PDF-flattened text safe: an unmarked
      clause pushed onto the same line is still a boundary and cannot be
      swallowed into a marked clause's body.

    The boundaries are clause-aware (a number in running text such as
    "版本 2.1" / "金额 249.5 万" / "地址 10.1.1.2" is NOT a clause start),
    and PDF hard wraps inside a body are absorbed by whitespace normalization.

    The full clause set (marked + unmarked) is what source anchoring is
    resolved against (GAP F): a source_quote must uniquely locate ONE numbered
    clause before it can ever map to a ★ / ▲ entry.
    """
    if not content or not content.strip():
        return []
    starts: set[int] = set()
    for m in _LINE_CLAUSE_RE.finditer(content):
        starts.add(m.start())
    for m in _MARKED_ANYWHERE_RE.finditer(content):
        starts.add(m.start())
    for m in _SENTENCE_CLAUSE_RE.finditer(content):
        starts.add(m.start("ref"))
    if not starts:
        return []
    bounds = sorted({*starts, len(content)})
    out: list[tuple[str, str | None, str]] = []
    for i in range(len(bounds) - 1):
        seg = content[bounds[i]: bounds[i + 1]]
        body = _normalize_ws(seg)
        head = _REF_HEAD_RE.match(body)
        if not head:
            continue
        marker = head.group("marker")
        ref_m = _REF_RE.match(body)
        ref = ref_m.group(0) if ref_m else ''  # head already matched, so this holds
        out.append((ref, marker, body))
    return out


def parse_marked_clauses(content: str) -> list[tuple[str, str, str]]:
    """Marked clauses only (★ / ▲ / △, parser-level): (clause_ref, marker, body).

    Backwards-compatible view over :func:`parse_numbered_clauses` used by the
    entry builder; △ is kept here as auxiliary evidence but never enters the
    B2-04 index / matrix / quality gate.
    """
    return [
        (ref, marker, body)
        for ref, marker, body in parse_numbered_clauses(content)
        if marker is not None
    ]


def _clause_summary(body: str, head_end: int) -> str:
    """Short first-sentence summary for the matrix 要求摘要 cell (≤40 chars)."""
    rest = body[head_end:]
    first = re.split(r"[。；;\n]", rest, maxsplit=1)[0]
    first = re.sub(r"\s+", " ", first).strip()
    if not first:
        return "—"
    return first if len(first) <= 40 else first[:40] + "…"


def _cut_after_verb(item: str) -> str:
    """Cut a list item after its LAST provision verb, so the extracted phrase
    is the material noun itself ("项目团队须提供名单" → "名单")."""
    cut_at = -1
    verbs = (
        "须分别提供", "需分别提供", "应分别提供", "分别提供",
        "须提供", "需提供", "应提供", "须提交", "需提交", "应提交",
        "须出具", "需出具", "应出具", "须递交", "须出示",
        "提供", "提交", "出具", "递交", "出示", "签订", "签署",
        "加盖", "盖章", "交付", "分别", "须", "需", "应",
    )
    for v in verbs:
        idx = item.rfind(v)
        if idx >= 0:
            cut_at = max(cut_at, idx + len(v))
    return item[cut_at:].strip() if cut_at >= 0 else item.strip()


def _extract_proofs(body: str) -> tuple[list[str], list[str], list[str], list[str]]:
    """(phrases, keywords, short_form_items, original_sentences) from a clause.

    Only sentences containing a provision verb contribute. The leading clause
    ref + marker prefix is stripped; PDF hard wraps are absorbed by removing
    ALL whitespace inside each sentence BEFORE keyword matching, so a keyword
    split across a wrap ("配置截\\n图") still matches. Each sentence is then
    split into list items (、，,及和与), the longest proof keyword inside an
    item is attributed, and the item is cut after its last provision verb. A
    bare keyword at item start followed by a co-reference suffix ("截图均…") is
    not a new material. Short-form items collapse N phrases of the same
    keyword into "截图（3项）" so the matrix cell stays short (the detail block
    keeps the full phrases).
    """
    body = _HEAD_RE.sub("", body, count=1)
    raw_sentences = [s.strip() for s in re.split(r"[。；;]+", body) if s.strip()]
    pairs: list[tuple[str, str]] = []
    originals: list[str] = []
    for raw in raw_sentences:
        sent = re.sub(r"\s+", "", raw)  # wrap-proof matching surface
        if not any(v in sent for v in _PROVISION_VERBS):
            continue
        items = [it for it in re.split(r"[、，,及和与]+", sent) if it]
        sentence_contributed = False
        for item in items:
            kw = ""
            for candidate in _PROOF_KEYWORDS:  # longest-first
                if candidate in item:
                    kw = candidate
                    break
            if not kw:
                continue
            kw_pos = item.index(kw)
            after = item[kw_pos + len(kw): kw_pos + len(kw) + 1]
            # NB: `after` must be non-empty — the empty string is a substring
            # of every string, so a bare check would skip every item ending
            # exactly at the keyword.
            if kw_pos == 0 and after and after in _COREF_SUFFIX:
                # "截图均加盖投标人公章" refers to the screenshots just listed.
                continue
            phrase = _cut_after_verb(item)
            if not phrase:
                continue
            if not any(p == phrase for p, _ in pairs):
                pairs.append((phrase, kw))
                sentence_contributed = True
        if sentence_contributed and raw not in originals:
            originals.append(raw)
    groups: dict[str, list[str]] = {}
    for phrase, kw in pairs:
        groups.setdefault(kw, []).append(phrase)
    # Short-form items keep appearance order (first occurrence of a keyword
    # group emits the group once: "截图（3项）").
    short: list[str] = []
    emitted: set[str] = set()
    for phrase, kw in pairs:
        if kw in emitted:
            continue
        emitted.add(kw)
        items = groups[kw]
        if len(items) == 1:
            short.append(items[0])
        else:
            short.append(f"{kw}（{len(items)}项）")
    phrases = [p for p, _ in pairs]
    keywords = sorted({kw for _, kw in pairs})
    return phrases, keywords, short, originals


def _entry_sort_key(e: TenderResponseEntry) -> tuple:
    ref_nums = tuple(int(x) for x in re.findall(r"\d+", e.clause_ref) or [0])
    return (_MARKER_ORDER.get(e.marker, 9), ref_nums, e.source_title, e.clause_ref)


def map_requirements_to_entries(
    entries: list[TenderResponseEntry],
    requirements,
    clauses_by_source: dict[str, list[tuple[str, str | None, str]]],
) -> None:
    """Anchor Requirements onto clauses (trust boundary, see module doc).

    Uniqueness is judged against the FULL numbered-clause set of the
    requirement's own source (marked AND unmarked):

    - the requirement's `source_quote` must be contained in EXACTLY ONE
      numbered clause of that source;
    - only if that unique clause carries a ★ / ▲ marker may the requirement
      map to the corresponding entry — a quote uniquely located in an
      unmarked clause is never promoted into ★ / ▲ (GAP F);
    - a quote contained in several clauses (including one marked + one
      unmarked, or two unmarked) is ambiguous and maps to none.

    Multiple Requirements may map to one clause (atomic requirements).
    """
    for req in requirements:
        quote = _compact(getattr(req, "source_quote", None) or "")
        if not quote:
            continue
        source_id = getattr(req, "source_id", None)
        if not source_id:
            continue
        clauses = clauses_by_source.get(source_id, [])
        hits = [
            (ref, marker, body)
            for (ref, marker, body) in clauses
            if quote in _compact(body)
        ]
        if len(hits) != 1:
            continue  # none / ambiguous → unmapped, never guessed
        _ref, marker, _body = hits[0]
        if marker not in KEY_MARKERS:
            # uniquely located in an UNMARKED clause → never upgrades to ★ / ▲
            continue
        # The unique clause's body pins down the entry even when the same
        # source has abnormal duplicate refs (two "1.1★" clauses) — the quote
        # was unique to ONE clause body, so only that entry may receive it.
        body_compact = _compact(_body)
        target = [
            e
            for e in entries
            if e.source_id == source_id
            and e.marker == marker
            and e.clause_ref == _ref
            and e.body_compact == body_compact
        ]
        if len(target) != 1:
            continue  # entry not found / duplicated refs → fail closed
        code = getattr(req, "code", None)
        if code:
            target[0].mapped_requirement_codes.append(code)
    for e in entries:
        e.mapped_requirement_codes = sorted(set(e.mapped_requirement_codes))


def build_tender_response_index(inputs, requirements) -> TenderResponseIndex:
    """Clause-first index over all customer inputs (deterministic)."""
    legend = _detect_marker_legend(
        "\n".join((getattr(i, "content", None) or "") for i in (inputs or []))
    )
    entries: list[TenderResponseEntry] = []
    clauses_by_source: dict[str, list[tuple[str, str | None, str]]] = {}
    for source in inputs or []:
        content = getattr(source, "content", None) or ""
        clauses = parse_numbered_clauses(content)
        clauses_by_source[source.id] = clauses
        for ref, marker, body in clauses:
            if marker not in KEY_MARKERS:
                # △ and unmarked clauses stay parser-level evidence — never a
                # B2-04 delivery-quality obligation.
                continue
            head = _HEAD_RE.match(body)
            head_end = head.end() if head else 0
            phrases, keywords, short, originals = _extract_proofs(body)
            entries.append(
                TenderResponseEntry(
                    source_id=source.id,
                    source_title=source.title or "—",
                    clause_ref=ref,
                    marker=marker,
                    marker_label=marker_label(marker, legend),
                    summary=_clause_summary(body, head_end),
                    body=body,
                    proof_phrases=phrases,
                    proof_keywords=keywords,
                    proof_short=short,
                    proof_original=originals,
                )
            )
    map_requirements_to_entries(entries, requirements or [], clauses_by_source)
    entries.sort(key=_entry_sort_key)
    return TenderResponseIndex(
        entries=entries, legend=legend, clauses_by_source=clauses_by_source
    )


# ---------------------------------------------------------------------------
# Deterministic rendering + injection
# ---------------------------------------------------------------------------


def _cell(text: str) -> str:
    """Sanitize a table cell so it can never break the renderer."""
    return str(text).replace("|", "｜").strip()


def render_tender_response_section(index: TenderResponseIndex) -> str:
    """The full section: disclaimer + matrix table + per-clause detail blocks.

    Table cells stay short (summary ≤40 chars, short-form proof list); the
    full clause text and full proof phrases live in the detail blocks below
    the table so Word/PDF renderers never choke on long cells.

    Each entry is addressable twice:
    - one matrix row carrying 来源 (source title) + marker + clause_ref +
      mapped codes, so two inputs with the same "1.1★" are visibly distinct;
    - one detail block headed with a stable per-entry token
      (`### ★ 1.1 / RQ-A · 采购需求 A · #1`) that the quality gate uses to
      locate the block uniquely (even for duplicate refs inside one source).
    """
    lines = [TENDER_RESPONSE_HEADING, "", f"> {_DISCLAIMER}", ""]
    lines += [
        "| 来源 | 标记 | 条款 | Requirement | 要求摘要 | 证明材料 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for e in index.entries:
        req_col = " / ".join(e.mapped_requirement_codes) if e.is_mapped else "未映射"
        proof_col = " + ".join(e.proof_short) if e.proof_short else _NO_PROOF_TEXT
        lines.append(
            f"| {_cell(e.source_title)} | {_cell(e.marker_label)} | {_cell(e.clause_ref)} "
            f"| {_cell(req_col)} | {_cell(e.summary)} | {_cell(proof_col)} |"
        )
    lines.append("")
    for n, e in enumerate(index.entries, start=1):
        req_head = " / ".join(e.mapped_requirement_codes) if e.is_mapped else "未映射"
        title = _normalize_ws(e.source_title)
        lines += [
            f"### {e.marker} {e.clause_ref} / {req_head} · {title} · #{n}",
            "",
            "客户原文要求：",
            e.body,
            "",
        ]
        if e.proof_phrases:
            lines.append("证明材料要求：")
            lines += [f"- {p}" for p in e.proof_phrases]
            if e.proof_original:
                lines += ["", "证明材料原文：", "；".join(e.proof_original)]
        else:
            lines.append(f"证明材料要求：{_NO_PROOF_TEXT}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def inject_tender_response(
    content: str, index: TenderResponseIndex, doc_type: str
) -> str:
    """Append the deterministic matrix to a generated document.

    Idempotent: an existing section (identified by the fixed heading) is
    replaced, never duplicated — ``inject(inject(c)) == inject(c)``. No-op for
    ordinary projects (no ★ / ▲ clauses) and for doc types outside
    ``TENDER_DOC_TYPES``.
    """
    text = content or ""
    if index.is_noop:
        return text
    if doc_type not in TENDER_DOC_TYPES:
        return text
    section = render_tender_response_section(index)
    if TENDER_RESPONSE_HEADING in text:
        head_pos = text.index(TENDER_RESPONSE_HEADING)
        before = text[:head_pos].rstrip() + "\n"
        after = head_pos + len(TENDER_RESPONSE_HEADING)
        nxt = text.find("\n## ", after)
        tail = text[nxt:] if nxt >= 0 else ""
        text = before + tail.lstrip("\n")
    return text.rstrip() + "\n\n" + section


# ---------------------------------------------------------------------------
# Quality gate (documents_quality integration)
# ---------------------------------------------------------------------------


def _tender_section_region(content: str) -> str:
    """The matrix section text (heading … next h2 or end of document)."""
    if TENDER_RESPONSE_HEADING not in content:
        return ""
    start = content.index(TENDER_RESPONSE_HEADING)
    nxt = content.find("\n## ", start + len(TENDER_RESPONSE_HEADING))
    return content[start:] if nxt < 0 else content[start:nxt]


def _entry_detail_block(section: str, e: TenderResponseEntry, n: int) -> str:
    """The rendered detail block for ONE entry (its `###` heading onward).

    The block is located by the entry's stable per-entry token `#<n>` (the
    entry's deterministic index in the sorted entries list), so two sources —
    or two abnormal clauses inside one source — sharing the same
    marker + clause_ref can never satisfy or pollute each other's check.

    The block is the per-entry authoritative evidence: it carries the marker +
    clause ref, the mapped RQ codes (in the heading) and the full proof-phrase
    list (in the 证明材料要求 section). Quality checks are therefore
    clause-local — one entry's missing proof can never be satisfied by another
    entry's similar proof, by the disclaimer, or by the document body.
    """
    pat = re.compile(
        rf"^#{{3,4}}\s+{re.escape(e.marker)}\s*{re.escape(e.clause_ref)}\s*/\s*"
        rf"[^\n]*·\s*#{n}\s*$",
        re.MULTILINE,
    )
    m = pat.search(section)
    if not m:
        return ""
    start = m.start()
    nxt = re.compile(r"^#{3,4}\s+", re.MULTILINE).search(section, start + 1)
    end = nxt.start() if nxt else len(section)
    return section[start:end]


def _proof_region(block: str) -> str:
    """The 证明材料要求 list inside a detail block (ends at 证明材料原文:).

    Only this list carries the proof mapping; the clause body (客户原文要求) and
    the disclaimer must never count as proof evidence, and a short-form matrix
    cell like "截图（3项）" is outside the detail block entirely.
    """
    start = block.find("证明材料要求：")
    if start < 0:
        return ""
    end = block.find("证明材料原文：", start)
    if end < 0:
        end = len(block)
    return block[start:end]


def _parse_matrix_rows(section: str) -> list[list[str]]:
    """Table rows of the matrix (from the table header to the first `###`).

    Returns each row's cells; the header and the `---` separator are skipped.
    """
    rows: list[list[str]] = []
    for ln in section.splitlines():
        if ln.startswith("### "):
            break
        if not ln.startswith("| "):
            continue
        cells = [c.strip() for c in ln.strip().strip("|").split("|")]
        if len(cells) < 4:
            continue
        if cells[0] in ("来源", "标记", "---"):
            continue
        if all(not c for c in cells):
            continue
        rows.append(cells)
    return rows


def _check_matrix_rows(section: str, index) -> list[dict]:
    """Entry-local verification of the MATRIX ROWS themselves.

    Each entry requires one row matching its full identity (来源 title, marker
    label, clause ref, mapped Requirement column). Matching is count-based, so
    two identical rows (e.g. an abnormal duplicate ref inside one source) each
    need their own row — deleting one of two twin rows is still detected.
    """
    rows = _parse_matrix_rows(section)
    needed: dict[tuple[str, str, str, str], int] = {}
    for e in index.entries:
        req_col = " / ".join(e.mapped_requirement_codes) if e.is_mapped else "未映射"
        key = (_cell(e.source_title), _cell(e.marker_label), _cell(e.clause_ref), _cell(req_col))
        needed[key] = needed.get(key, 0) + 1
    have: dict[tuple[str, str, str, str], int] = {}
    for cells in rows:
        key = (_cell(cells[0]), _cell(cells[1]), _cell(cells[2]), _cell(cells[3]))
        have[key] = have.get(key, 0) + 1
    missing: list[dict] = []
    for e in index.entries:
        req_col = " / ".join(e.mapped_requirement_codes) if e.is_mapped else "未映射"
        key = (_cell(e.source_title), _cell(e.marker_label), _cell(e.clause_ref), _cell(req_col))
        if have.get(key, 0) < needed[key]:
            missing.append(
                {"fact": f"{e.marker} 条款 {e.clause_ref} 应答行缺失", "target": "tender"}
            )
    return missing


def check_tender_response(doc_type: str, content: str, index) -> list[dict]:
    """Deterministic clause-local completeness checks for the tender matrix.

    Two independent verifications, both entry-local:
    - the MATRIX ROW for each entry must exist with the correct 来源 title,
      marker label, clause ref and mapped codes (count-based, so twin rows
      never fake a PASS);
    - the entry's OWN detail block (located by its stable `#<n>` token) must
      carry the marker + clause_ref, every mapped RQ code, and every proof
      phrase in its 证明材料要求 list (the disclaimer and other entries never
      count as evidence).

    Returns missing_fact entries ({fact, target}); non-empty means the document
    must be `needs_review` (document integrity quality control — this never
    escalates to a Review Gate blocker).
    """
    if index is None or index.is_noop:
        return []
    if doc_type not in TENDER_DOC_TYPES:
        return []
    missing: list[dict] = []
    section = _tender_section_region(content)
    missing += _check_matrix_rows(section, index)
    for n, e in enumerate(index.entries, start=1):
        block = _entry_detail_block(section, e, n)
        block_compact = _compact(re.sub(r"[*_`#>|]+", "", block))
        key = f"{e.marker}{e.clause_ref}"
        if key not in block_compact:
            missing.append(
                {"fact": f"{e.marker} 条款 {e.clause_ref} 应答行缺失", "target": "tender"}
            )
            continue
        if e.is_mapped:
            for code in e.mapped_requirement_codes:
                if code not in block_compact:
                    missing.append(
                        {
                            "fact": f"{e.marker} 条款 {e.clause_ref} 映射需求 {code} 缺失",
                            "target": "tender",
                        }
                    )
        else:
            # Fail visible: a marked clause with no anchored Requirement is a
            # tender-completeness gap, never a silent skip.
            missing.append(
                {
                    "fact": f"{e.marker} 条款 {e.clause_ref} 未映射到结构化需求",
                    "target": "requirements",
                }
            )
        # Proof completeness is clause-local and per-phrase.
        proof = _compact(re.sub(r"[*_`#>|]+", "", _proof_region(block)))
        for phrase in e.proof_phrases:
            if _compact(phrase) not in proof:
                missing.append(
                    {
                        "fact": f"{e.marker} 条款 {e.clause_ref} 证明材料要求缺失",
                        "target": "tender",
                    }
                )
                break
    # The same physical defect (e.g. a row AND its block both deleted) must
    # not produce duplicate facts.
    seen: set[tuple[str, str]] = set()
    out: list[dict] = []
    for m in missing:
        k = (m["fact"], m["target"])
        if k not in seen:
            seen.add(k)
            out.append(m)
    return out
