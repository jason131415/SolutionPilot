"""Conservative, source-backed correction of scored preferences."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any


_SCORE = re.compile(r"(?:得|计|最高(?:得)?|最多(?:得)?)\s*\d+(?:\.\d+)?\s*分|否则(?:得)?\s*0\s*分")
_PREFERENCE = re.compile(r"证书|认证|资质|备案|著作权|软著|业绩|案例|荣誉|学历|资历|学科背景|项目经验|证明材料|测评")
_HARD = re.compile(
    r"否决投标|投标无效|无效投标|废标|资格性(?:审查|检查).{0,16}(?:不通过|不合格)"
    r"|符合性(?:审查|检查).{0,16}(?:不通过|不合格)"
    r"|(?:未|不)(?:持有|具备|满足|提供).{0,35}不得(?:进入|参与|验收|上线|交付)"
    r"|不得(?:进入生产|参与验收|上线|交付)"
)
_TECHNICAL = re.compile(r"(?:系统|平台|模块|产品|服务)(?:.{0,12})(?:支持|实现|具备|提供)(?:.{0,20})(?:功能|能力|性能|响应|接口|加密|审计)")
_TEAM_SCALE = re.compile(r"(?:团队|人员)(?:.{0,30})(?:不少于|至少|≥|\d+\s*人)")
_TEAM_ADMIN = re.compile(r"人员不得.{0,12}更换|人员未经.{0,15}同意.{0,8}更换|社保缴纳|拟派团队人员表")
_SCORING_HEADING = re.compile(r"评分内容分值评分标准|评标细则|评分标准|加分项")
_OBLIGATION_HEADING = re.compile(r"技术需求|技术要求|项目组织|合同要求|合同义务|资格性要求|符合性要求")
_OBLIGATION_MODAL = re.compile(r"必须|应当|须|均需|不得")
_DIRECT_DUTY = re.compile(r"必须|应当|须|均需|不得|不少于|至少")


@dataclass(frozen=True)
class RequirementSemantics:
    kind: str  # mandatory_requirement | scored_preference | unknown
    reason: str
    evidence: str


def _compact(value: str) -> str:
    return re.sub(r"\s+", "", value or "")


def _scoring_region(content: str) -> str:
    table = content.find("评分内容分值评分标准")
    if table >= 0:
        return content[table:]
    matches = list(_SCORING_HEADING.finditer(content))
    return content[matches[-1].start():] if matches else ""


def _score_evidence(quote: str, content: str, *, cross_source: bool = False) -> str | None:
    """Require the same quoted criterion and an adjacent numeric consequence."""
    compact_quote = _compact(quote)
    region = _scoring_region(_compact(content))
    if not compact_quote or not region:
        return None
    unnumbered = re.sub(r"^(?:（?\d+[）).、])", "", compact_quote)
    # A shortened subject anchor cannot establish cross-source identity.
    anchors = [compact_quote, unnumbered] if cross_source else [
        compact_quote, unnumbered, compact_quote[:24], unnumbered[:24],
        compact_quote[:16], unnumbered[:16],
    ]
    minimum = 12 if cross_source else 6
    quoted_scores = {match.group() for match in _SCORE.finditer(compact_quote)}
    for anchor in dict.fromkeys(a for a in anchors if len(a) >= minimum):
        start = 0
        while (position := region.find(anchor, start)) >= 0:
            # Never borrow points from a preceding table row. When the quote
            # itself contains points, the source must show that same number.
            nearby = region[position:position + max(len(anchor), 24) + (120 if cross_source else 260)]
            score = next((match for match in _SCORE.finditer(nearby)
                          if not quoted_scores or match.group() in quoted_scores), None)
            if cross_source and score and score.start() >= len(anchor):
                # A later table row's points cannot validate this criterion.
                following = region[position + len(anchor):position + len(anchor) + 120]
                boundary = re.search(r"[。；;]", following)
                score_after = _SCORE.search(following)
                if boundary and (score_after is None or boundary.start() < score_after.start()):
                    score = None
            if score:
                return nearby[max(0, score.start() - 20):min(score.end() + 24, len(nearby))]
            start = position + len(anchor)
    return None


def _independent_obligation(quote: str, content: str) -> bool:
    """A separately stated hard consequence or technical/contract duty wins."""
    compact = _compact(content)
    anchor = re.sub(r"^(?:（?\d+[）).、])", "", _compact(quote))
    if not anchor:
        return False
    region = _scoring_region(compact)
    body = compact[:len(compact) - len(region)] if region else compact
    # Match a quoted criterion in the technical body even when that body
    # inserts a modal ("必须同时持有" vs "同时持有"). This normalization is
    # evidence-only and never changes customer/model text.
    modal_free_body = re.sub(r"必须|均需|须(?=持有|具备|同时|提供)", "", body)
    if (anchor in modal_free_body and _OBLIGATION_HEADING.search(body)
            and _OBLIGATION_MODAL.search(body)):
        return True
    position = compact.find(anchor)
    if position < 0:
        return False
    local = compact[max(0, position - 100):position + len(anchor) + 100]
    if _HARD.search(local):
        return True
    if position < len(compact) - len(region) and _OBLIGATION_HEADING.search(compact[:position + 1]):
        return bool(_OBLIGATION_MODAL.search(local))
    return False


def classify_requirement_semantics(item: Any, sources: Iterable[Any]) -> RequirementSemantics:
    """Classify a requirement from its anchored customer source, never priority.

    The scored branch is the same conservative decision used by FIX05. A
    missing source or an unanchored quote cannot establish an obligation.
    """
    sources = tuple(sources)
    def value(key: str) -> Any:
        return item.get(key) if isinstance(item, dict) else getattr(item, key, None)

    source_id = value("source_id")
    primary = next((s for s in sources if str(getattr(s, "id", "")) == str(source_id)), None)
    if primary is None and source_id is None and len(sources) == 1:
        primary = sources[0]
    if primary is None:
        return RequirementSemantics("unknown", "source row unavailable", "")
    quote = value("source_quote") or ""
    title = value("title") or ""
    description = value("description") or ""
    primary_content = primary.content or ""
    grounded_quote = _compact(quote)
    normalized_content = re.sub(
        r"必须|均需|须(?=持有|具备|同时|提供)", "", _compact(primary_content)
    )
    anchored_prefix = grounded_quote[:24] if len(grounded_quote) >= 24 else ""
    if not grounded_quote or (
        grounded_quote not in _compact(primary_content)
        and grounded_quote not in normalized_content
        and (not anchored_prefix or anchored_prefix not in _compact(primary_content))
    ):
        return RequirementSemantics("unknown", "quote is not anchored in source row", "")
    subject = f"{title} {description} {quote}"
    if any(_independent_obligation(quote, s.content or "") for s in sources):
        return RequirementSemantics("mandatory_requirement", "independent source obligation or hard gate", quote)
    evidence = _score_evidence(quote, primary_content)
    if evidence is None and _SCORE.search(quote):
        anchor = _compact(quote)[:24]
        if (len(anchor) >= 12 and _compact(quote) in _compact(primary_content)):
            evidence = _SCORE.search(quote).group()  # type: ignore[union-attr]
    if evidence is None:
        for source in sources:
            if source is not primary:
                evidence = _score_evidence(quote, source.content or "", cross_source=True)
                if evidence is not None:
                    break
    if (evidence is not None and _PREFERENCE.search(subject)
            and not _TECHNICAL.search(subject) and not _HARD.search(subject)
            and not ((_TEAM_SCALE.search(subject) or _TEAM_ADMIN.search(subject))
                     and not _PREFERENCE.search(subject))):
        return RequirementSemantics("scored_preference", "numeric score consequence without independent obligation", evidence)
    if _HARD.search(quote):
        return RequirementSemantics("mandatory_requirement", "explicit hard consequence", quote)
    if (_TEAM_SCALE.search(quote) or _TEAM_ADMIN.search(quote)
            or ((_DIRECT_DUTY.search(quote) or _TECHNICAL.search(quote))
                and evidence is None)):
        return RequirementSemantics("mandatory_requirement", "source states an independent duty", quote)
    return RequirementSemantics("unknown", "source does not establish obligation level", quote)


def apply_priority_semantics(item: dict, sources: Iterable[Any]) -> dict:
    """Cap a proven scored preference at P2; preserve ambiguous obligations."""
    result = dict(item)
    verdict = classify_requirement_semantics(item, sources)
    if verdict.kind != "scored_preference":
        return result
    title = item.get("title") or ""
    description = item.get("description") or ""
    result["priority"] = "P2"
    result["title"] = title if title.startswith("评分条件：") else f"评分条件：{title}"
    original = description.strip() or title
    result["description"] = f"该项属于评分条件。原始条件：{original}。评分依据：{verdict.evidence}"
    return result
