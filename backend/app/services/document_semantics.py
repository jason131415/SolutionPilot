"""技术方案正文关键义务核验；原文补录和来源引用不构成方案承诺。"""
import re

from app.services.solution_semantics import critical_kinds, text_of, verify_critical


def critical_document_issues(doc_type, content, requirements):
    if doc_type != "technical_proposal":
        return []
    body = (content or "").split("## 需求原文补录")[0].split("## 需求依据与原始材料关联")[0]
    body = "\n".join(line for line in body.splitlines() if not re.match(r"\s*(?:>|来源引用[：:]|原文摘录[：:])", line))
    # A prohibition on claiming certification is not itself a claim. Remove
    # only the explicit negative phrase; an actual assertion elsewhere survives.
    body = re.sub(r"(?:不得|不能|不应|不)宣称已持有", "持证状态待核验", body)
    missing = []
    for req in requirements:
        if req.status == "rejected" or not critical_kinds(text_of(req)):
            continue
        check_body = body
        if critical_kinds(text_of(req)) == ["tiered_sla"]:
            # Unrelated module boundaries (e.g. not replacing an existing SSO)
            # must not be read as an SLA disclaimer. Keep every SLA section and
            # document-wide disclaimers, so contrary service commitments remain.
            sections = re.split(r"(?m)(?=^#{1,4} )", body)
            selected = [s for s in sections if re.search(r"SLA|[一二三123]级故障", s, re.I)]
            selected += [line for line in body.splitlines() if re.search(r"(?:本文|本方案|全文|全部|所有).{0,20}(?:不承诺|不保证|仅供参考|不构成承诺)", line)]
            check_body = "\n".join(selected)
        result = verify_critical(text_of(req), check_body)
        if result["state"] != "PASS":
            issues = "；".join(issue for c in result["checks"] for issue in c["issues"])
            missing.append({"fact": f"{req.code} 技术方案正文关键义务未通过：{issues}", "target": "solution"})
    return missing
