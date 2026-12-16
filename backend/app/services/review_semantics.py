"""Source-backed semantic validation of model Review findings before storage."""

from __future__ import annotations

import re
from typing import Any

from app.services.priority_semantics import classify_requirement_semantics

_RQ_CODE = re.compile(r"\bRQ-\d+\b", re.I)
_MANDATORY_CONSEQUENCE = re.compile(
    r"必须满足|须满足|硬性要求|强制要求|(?:上线|交付|验收|合规)(?:前提|硬约束)"
    r"|(?:上线|交付|验收)前(?:必须|须|应当|需)"
    r"|(?:不得|不能|无法)(?:上线|交付|验收)|验收失败|必须取得.{0,30}(?:上线|交付|验收)"
    r"|客户硬需求未覆盖|安全合规硬冲突"
)


class ReviewSemanticError(ValueError):
    """The model's requirement attribution cannot be safely persisted."""


def _value(row: Any, key: str) -> Any:
    return row.get(key) if isinstance(row, dict) else getattr(row, key, None)


def _finding_text(finding: dict) -> str:
    return " ".join(str(finding.get(key) or "") for key in
                    ("title", "description", "recommendation"))


def _scoring_finding(finding: dict, requirements: list[Any], codes: list[str]) -> dict:
    names = "；".join(f"{_value(req, 'code')}《{_value(req, 'title')}》" for req in requirements)
    return {
        **finding,
        "category": "投标评分",
        "title": f"[评分项] {', '.join(codes)} 的响应证据待核查",
        "description": (
            f"相关条目 {names} 属于投标评分条件。当前评审指出其响应或证明材料需要核查，"
            "可能影响投标得分；该评分条件本身不构成本期交付、上线或验收硬约束。"
        ),
        "recommendation": "确认是否争取相关评分项；如争取，核对并补充投标响应及证明材料。",
        "blocking": False,
        "blocking_category": None,
        "related_requirement_codes": codes,
    }


def validate_findings_isolated(
    findings: list[dict], requirements: list[Any], customer_inputs: list[Any],
) -> tuple[list[dict], list[dict]]:
    """Per-finding validation (RC4-B2 / D-05).

    Run 04 lost an entire valid review because ONE finding cited a requirement
    in prose without a structured reference: the validator raised, and the
    caller threw away all 64 findings and wrote a 3-finding fallback instead.

    Here each finding is judged on its own. A rejected finding never reaches
    `Review.findings`, but it also no longer poisons the ones that are sound.

    Returns ``(kept, rejected)``. `rejected` entries carry `blocking` so the
    caller can fail closed: a rejected finding that claimed to be blocking must
    NOT be silently dropped — an untrusted blocking verdict is not "no
    verdict", it is an unverified one, so the whole review stays on the
    deterministic fallback (D-05).
    """
    kept: list[dict] = []
    rejected: list[dict] = []
    for index, original in enumerate(findings):
        try:
            validated = validate_or_reconcile_review_findings(
                [original], requirements, customer_inputs,
            )
        except ReviewSemanticError as exc:
            rejected.append({
                "index": index,
                "reason": str(exc),
                "blocking": bool(original.get("blocking"))
                or bool(original.get("blocking_category")),
                "related_requirement_codes": list(
                    original.get("related_requirement_codes") or []
                ),
                "title": original.get("title"),
            })
            continue
        kept.extend(validated)
    return kept, rejected


def validate_or_reconcile_review_findings(
    findings: list[dict], requirements: list[Any], customer_inputs: list[Any],
) -> list[dict]:
    """Keep useful scored findings; reject attribution that cannot be trusted.

    A mixed finding with a hard consequence cannot be split by deterministic
    text processing without inventing which clause supports that consequence.
    The caller switches that whole LLM review to the rule-based fallback.
    """
    by_code = {str(_value(req, "code")): req for req in requirements}
    verdicts = {code: classify_requirement_semantics(req, customer_inputs)
                for code, req in by_code.items()}
    result: list[dict] = []
    for index, original in enumerate(findings):
        finding = dict(original)
        raw_codes = finding.get("related_requirement_codes") or []
        if not isinstance(raw_codes, list) or any(not isinstance(code, str) for code in raw_codes):
            raise ReviewSemanticError(f"finding[{index}] has invalid requirement references")
        codes = list(dict.fromkeys(raw_codes))
        unknown = [code for code in codes if code not in by_code]
        if unknown:
            raise ReviewSemanticError(f"finding[{index}] references unknown requirement code: {', '.join(unknown)}")
        text = _finding_text(finding)
        textual_codes = {code.upper() for code in _RQ_CODE.findall(text)}
        if textual_codes - set(codes):
            # B2-R4-F-05: the finding names RQ codes in prose WITHOUT structured
            # references. Run 04 lost the whole review exactly here. Recover
            # them into the structured field only when every named code
            # resolves UNIQUELY to a current-project authoritative requirement;
            # an unknown / cross-project code is still rejected — a dangling
            # attribution must never be invented.
            unknown_textual = sorted((textual_codes - set(codes)) - set(by_code))
            if unknown_textual:
                raise ReviewSemanticError(
                    f"finding[{index}] names requirement code(s) in prose that "
                    "cannot be resolved to this project's requirements: "
                    + ", ".join(unknown_textual)
                )
            recovered = sorted(textual_codes - set(codes))
            # Deterministic, unique resolution succeeded: repair the structured
            # field (never overwrite the provider's own prose) and leave an
            # audit trail on the finding itself.
            finding["rq_recovery"] = {
                "recovered_from_prose": recovered,
                "structured_before": list(dict.fromkeys(raw_codes)),
                "resolved": True,
            }
            codes = list(dict.fromkeys([*codes, *recovered]))
        if not codes:
            # A project hard consequence needs structured, source-backed
            # requirement attribution even when the model omits the RQ code
            # and paraphrases a short requirement title.
            if _MANDATORY_CONSEQUENCE.search(text):
                raise ReviewSemanticError(
                    f"finding[{index}] claims a hard consequence without structured requirement references"
                )
            # An exact, distinctive scored title is a requirement judgment even
            # if the provider omitted its structured reference.
            for code, req in by_code.items():
                if verdicts[code].kind != "scored_preference":
                    continue
                title = str(_value(req, "title") or "").removeprefix("评分条件：")
                if len(title) >= 8 and title in text:
                    raise ReviewSemanticError(f"finding[{index}] omitted reference to scored requirement {code}")
            finding["related_requirement_codes"] = []
            result.append(finding)
            continue
        kinds = {verdicts[code].kind for code in codes}
        if kinds == {"scored_preference"}:
            result.append(_scoring_finding(finding, [by_code[code] for code in codes], codes))
            continue
        if _MANDATORY_CONSEQUENCE.search(text) and "mandatory_requirement" not in kinds:
            raise ReviewSemanticError(
                f"finding[{index}] claims a hard consequence without source-backed mandatory evidence"
            )
        if "scored_preference" in kinds:
            if (finding.get("blocking") or finding.get("blocking_category")
                    or _MANDATORY_CONSEQUENCE.search(text)):
                raise ReviewSemanticError(
                    f"finding[{index}] mixes scored and other evidence with a hard consequence"
                )
            # Nonblocking mixed evidence remains visible, but its distinct
            # obligation levels are explicitly labelled in the finding.
            scored = ", ".join(code for code in codes if verdicts[code].kind == "scored_preference")
            other = ", ".join(code for code in codes if verdicts[code].kind != "scored_preference")
            marker = f"证据等级：{scored} 仅为投标评分条件；{other} 须按各自来源独立核查义务等级。"
            if marker not in (finding.get("description") or ""):
                finding["description"] = f"{finding.get('description') or ''} {marker}".strip()
        finding["related_requirement_codes"] = codes
        result.append(finding)
    return result
