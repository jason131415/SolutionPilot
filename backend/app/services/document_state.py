"""Authoritative, in-memory facts and explicit contradiction checks for documents."""

from collections import Counter
from dataclasses import dataclass
import re


def _compact(value: str) -> str:
    return re.sub(r"\s+|[*_`#>|]", "", value or "").lower()


@dataclass(frozen=True)
class DocumentFactSnapshot:
    requirements_total: int
    requirements_by_status: dict[str, int]
    clarifications_total: int
    clarifications_answered: int
    clarifications_open: int
    risks_total: int
    risks_by_severity: dict[str, int]
    risks_by_status: dict[str, int]
    review_exists: bool
    findings_total: int
    high_open: int
    critical_open: int
    blueprint_exists: bool
    key_assumptions_count: int
    open_decisions_count: int
    poc_exists: bool
    test_case_count: int
    delivery_exists: bool

    @classmethod
    def from_loaded(cls, requirements, clarifications, risks, blueprint, review, poc,
                    test_cases, delivery) -> "DocumentFactSnapshot":
        requirements = requirements or []
        clarifications = clarifications or []
        risks = risks or []
        test_cases = test_cases or []
        findings = (review.findings or []) if review else []
        return cls(
            len(requirements), dict(Counter(r.status for r in requirements)),
            len(clarifications), sum(c.status == "answered" for c in clarifications),
            sum(c.status != "answered" for c in clarifications),
            len(risks), dict(Counter(r.severity for r in risks)),
            dict(Counter(r.status for r in risks)), review is not None, len(findings),
            sum(f.get("severity") == "high" and f.get("status") != "acknowledged" for f in findings),
            sum(f.get("severity") == "critical" and f.get("status") != "acknowledged" for f in findings),
            blueprint is not None, len((blueprint.key_assumptions or []) if blueprint else []),
            len((blueprint.open_decisions or []) if blueprint else []), poc is not None,
            len(test_cases), delivery is not None,
        )

    def ledger(self) -> str:
        req = self.requirements_by_status
        sev = self.risks_by_severity
        status = self.risks_by_status
        return "\n".join([
            "【权威项目状态】（以下为结构化系统事实；不得改写数量、将非空数据写为空或自行增加条目）",
            f"需求总数{self.requirements_total}；confirmed={req.get('confirmed', 0)}；proposed={req.get('proposed', 0)}；rejected={req.get('rejected', 0)}",
            f"澄清总数{self.clarifications_total}；已回答{self.clarifications_answered}；未回答{self.clarifications_open}",
            f"项目风险登记总数{self.risks_total}；critical={sev.get('critical', 0)}；high={sev.get('high', 0)}；medium={sev.get('medium', 0)}；low={sev.get('low', 0)}；open={status.get('open', 0)}；mitigated={status.get('mitigated', 0)}；closed={status.get('closed', 0)}",
            f"评审：exists={str(self.review_exists).lower()}；findings={self.findings_total}；未关闭high={self.high_open}；未关闭critical={self.critical_open}",
            f"方案蓝图：exists={str(self.blueprint_exists).lower()}；关键假设={self.key_assumptions_count}；待决事项={self.open_decisions_count}",
            f"PoC：exists={str(self.poc_exists).lower()}；Test Cases={self.test_case_count}",
            f"Delivery：exists={str(self.delivery_exists).lower()}",
            "Project Risk Registry 与 Delivery Planner Risks 是两个数据域，不得合并统计。",
        ])


def check_document_state_consistency(doc_type: str, content: str,
                                     state: DocumentFactSnapshot, clarifications=(), risks=()) -> tuple[list[str], list[str]]:
    """Return (explicit contradictions, omitted inventory facts). No model calls."""
    text = _compact(content)
    contradictions: list[str] = []
    omissions: list[str] = []

    def conflict(pattern: str, label: str, when: bool) -> None:
        if when and re.search(pattern, text, re.I):
            contradictions.append(label)

    conflict(r"(?:问题总数|澄清(?:问题|事项|清单)?(?:总数|共|有|：|:))\D{0,5}0\s*(?:项|条|个)|(?:暂无|没有|无|未发现)(?:任何)?澄清(?:问题|事项)|澄清清单为空|澄清(?:问题|事项)?为空",
             "澄清非空却声明为零或为空", state.clarifications_total > 0)
    conflict(r"(?:项目风险登记|风险登记|风险总数|风险共|风险有|风险：|风险:)\D{0,5}0\s*(?:项|条|个)|(?:暂无|没有|无)(?:项目)?风险|风险(?:登记)?为空",
             "项目风险非空却声明为零或为空", state.risks_total > 0)
    conflict(r"(?:未提供|无|暂无|没有)(?:任何)?(?:评审(?:数据|结果|发现)|review(?:data|findings))|评审(?:发现|数据|结果)?为空",
             "评审非空却声明为空", state.review_exists and state.findings_total > 0)
    conflict(r"(?:未提供|无|暂无|没有)(?:方案)?蓝图|(?:方案)?蓝图(?:数据)?为空",
             "方案蓝图存在却声明为空", state.blueprint_exists)
    conflict(r"(?:未提供|无|暂无|没有)poc(?:数据|设计|结果)?|poc(?:数据)?为空",
             "PoC 存在却声明为空", state.poc_exists)

    def declared_counts(pattern: str, expected: int, label: str) -> None:
        for match in re.finditer(pattern, text, re.I):
            if int(match.group(1)) != expected:
                contradictions.append(f"{label}声明{match.group(1)}，实际{expected}")

    declared_counts(r"(?:问题总数|澄清(?:问题)?总数|澄清问题共)(?:为|是|共|有|计|[:：])*(\d+)(?:项|条|个)?", state.clarifications_total, "澄清总数")
    declared_counts(r"(?<!待)(?<!已)澄清[:：](\d+)(?:项|条|个)?", state.clarifications_total, "澄清总数")
    declared_counts(r"(?:项目风险登记|风险登记|风险总数|风险共)(?:总数|为|是|共|有|计|[:：])*(\d+)(?:项|条|个)?", state.risks_total, "项目风险总数")
    declared_counts(r"(?<![高中低重付解])风险[:：](\d+)(?:项|条|个)?", state.risks_total, "项目风险总数")
    if doc_type == "clarification_list":
        declared_counts(r"(?:已回答|已澄清)[:：]?(\d+)(?:项|条|个)?", state.clarifications_answered, "已回答数")
        declared_counts(r"(?:未回答|待回复|待澄清)[:：]?(\d+)(?:项|条|个)?", state.clarifications_open, "待回复数")
        for c in clarifications:
            if _compact(c.question) not in text:
                omissions.append(f"澄清问题缺失：{c.question[:40]}")
            if c.status == "answered" and c.answer and _compact(c.answer) not in text:
                omissions.append(f"澄清回答缺失：{c.question[:40]}")
    if doc_type == "risk_register":
        conflict(r"(?:全部|所有)(?:风险)?(?:为)?(?:high|高风险|高等级)",
                 "项目风险等级被写成全部高风险",
                 state.risks_total > state.risks_by_severity.get("high", 0))
        conflict(r"(?:全部|所有)(?:风险)?(?:都)?(?:未缓解|open)",
                 "项目风险状态被写成全部未缓解",
                 state.risks_total > state.risks_by_status.get("open", 0))
        for label, actual in (("critical", state.risks_by_severity.get("critical", 0)),
                              ("high", state.risks_by_severity.get("high", 0)),
                              ("medium", state.risks_by_severity.get("medium", 0)),
                              ("low", state.risks_by_severity.get("low", 0))):
            declared_counts(rf"(?<![a-z]){label}[:=：](\d+)(?:项|条|个)?", actual, f"{label}风险数")
        from app.services.document_generator import RISK_SEVERITY_CN, RISK_STATUS_CN
        for label, actual in state.risks_by_severity.items():
            declared_counts(rf"{RISK_SEVERITY_CN.get(label, label)}(?:等级|风险)?[:=：]?(\d+)(?:项|条|个)?", actual, f"{label}风险数")
        for r in risks:
            title = _compact(r.title)
            if title not in text:
                omissions.append(f"项目风险缺失：{r.title[:40]}")
                continue
            # The risk row must carry its actual severity and status, not merely
            # a correct total elsewhere in the document.
            row = next((line for line in content.splitlines() if title in _compact(line)), "")
            normalized_row = _compact(row)
            cells = {_compact(cell) for cell in row.split("|")} if "|" in row else set()
            severities = set(RISK_SEVERITY_CN) | set(RISK_SEVERITY_CN.values())
            statuses = set(RISK_STATUS_CN) | set(RISK_STATUS_CN.values()) | {"closed", "已关闭"}
            seen_severity = cells & severities
            seen_status = cells & statuses
            if seen_severity and not seen_severity & {r.severity, RISK_SEVERITY_CN.get(r.severity, "")}:
                contradictions.append(f"项目风险等级错误：{r.title[:40]}")
            if seen_status and not seen_status & {r.status, RISK_STATUS_CN.get(r.status, "")}:
                contradictions.append(f"项目风险状态错误：{r.title[:40]}")
            explicit_severity = re.search(r"severity[:=]([a-z]+)", normalized_row)
            explicit_status = re.search(r"status[:=]([a-z]+)", normalized_row)
            if explicit_severity and explicit_severity.group(1) != r.severity:
                contradictions.append(f"项目风险等级错误：{r.title[:40]}")
            if explicit_status and explicit_status.group(1) != r.status:
                contradictions.append(f"项目风险状态错误：{r.title[:40]}")
            if not any(x in normalized_row for x in (r.severity, RISK_SEVERITY_CN.get(r.severity, "")) if x):
                omissions.append(f"项目风险等级缺失：{r.title[:40]}")
            if not any(x in normalized_row for x in (r.status, RISK_STATUS_CN.get(r.status, "")) if x):
                omissions.append(f"项目风险状态缺失：{r.title[:40]}")
    return list(dict.fromkeys(contradictions)), omissions
