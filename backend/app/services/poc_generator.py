"""Requirement-driven, deterministic draft PoC design.

All current requirements are considered. Technical requirements are grouped by
validation dimension; independent customer metrics retain their own targets.
"""
from __future__ import annotations

import hashlib
import re
from collections import defaultdict

from app.services.delivery_basis import PENDING_CONFIRMATION, build_deployment_basis
from app.services.integration_scope import DELIVERY_SCOPE, delivery_scoped_integrations

_COMMERCIAL = (
    "预算", "付款", "支付比例", "支付合同", "合同价", "合同总价", "投标", "评分", "得分", "加分", "扣分",
    "证书得", "资质评分", "著作权", "知识产权归属", "违约金", "保函",
    "人员资质", "供应商资格", "评标", "中标", "报价", "商务条款",
    "保证金", "银行转账", "电汇", "费用", "退款金额", "合同款项",
)
_FORMAL_VALIDATION = (
    "初验", "终验", "正式验收", "验收报告", "试运行", "上线申请",
    "合同软件安装", "合同软件调试", "软件相关资料",
)
_OPERATIONAL_SLA = (
    "故障响应", "故障修复", "修复周期", "电话支持", "到达现场", "现场响应",
    "7*24", "7×24", "7x24", "7X24", "免费升级服务", "终身免费技术支持", "及时答复",
    "质保期内技术改进",
)
_POC_METRIC_SUBJECTS = (
    "页面", "API", "接口响应", "问答", "ASR", "语音识别", "并发", "在线用户",
    "知识库文件", "吞吐", "时延", "延迟",
)
_CONTRACT_PROCESS = (
    "团队人数", "服务团队", "培训师资", "实施周期", "免费运维", "运维期", "维保期",
    "合同签订", "合同终止", "合同执行", "采购项目", "采购人",
    "项目经理", "技术负责人", "项目团队", "保密承诺", "保密义务", "试运行申请",
    "租赁服务", "服务器租赁", "算力资源租赁", "交付物", "证明材料", "服务期限", "维护升级服务",
    "质量保障体系", "保密信息不得", "售后服务", "技术支持服务", "技术服务",
    "采购代理", "采购基础", "逐项应答", "技术先进成熟",
    "赔偿", "保密信息", "签字", "负全部责任", "协调配合", "招标文件要求",
)
_TECHNICAL = (
    "支持", "实现", "提供", "系统", "平台", "功能", "性能", "响应", "并发", "准确",
    "识别", "知识", "数据", "文件", "文档", "接口", "安全", "权限", "加密", "审计",
    "部署", "兼容", "国产", "信创", "不出域", "模型", "算法", "工作流", "Agent",
    "可用性", "吞吐", "检索", "生成", "在线用户", "首响", "ASR", "API",
)
_EXTERNAL_INTEGRATION = ("对接", "集成", "互联")
_METRIC_RE = re.compile(
    r"(?P<op>不超过|不高于|最多|至多|不少于|不低于|至少|达到|达|大于等于|小于等于|<=|>=|≤|≥)"
    r"\s*(?P<value>\d+(?:\.\d+)?)\s*(?P<unit>万种|万条|毫秒|分钟|小时|秒|年|ms|s|%|％|个|人|份|条|次|GB|TB|M|Mbps|tokens?)?",
    re.I,
)
_POSTFIX_RE = re.compile(
    r"(?P<value>\d+(?:\.\d+)?)\s*(?P<unit>万种|万条|毫秒|分钟|小时|秒|年|ms|s|%|％|个|人|份|条|次|GB|TB|M|Mbps|tokens?)"
    r"\s*(?P<op>以上|以下|以内|及以上|及以下)", re.I,
)
_OPERATOR = {
    "不超过": "≤", "不高于": "≤", "最多": "≤", "至多": "≤", "小于等于": "≤",
    "以下": "≤", "以内": "≤", "及以下": "≤", "<=": "≤", "≤": "≤",
    "不少于": "≥", "不低于": "≥", "至少": "≥", "达到": "≥", "达": "≥",
    "大于等于": "≥", "以上": "≥", "及以上": "≥", ">=": "≥", "≥": "≥",
}
_THEME_NAMES = {
    "performance": "性能", "concurrency": "并发用户", "accuracy_quality": "准确性与质量",
    "latency": "响应性能", "speech_asr": "语音识别", "knowledge_data": "知识与数据处理",
    "functional_workflow": "功能流程", "authorization_security": "权限隔离与安全",
    "data_residency": "数据不出域", "integration": "集成读路径", "ai_model": "AI 能力",
    "agent_workflow": "Agent 工作流", "document_generation": "文档生成",
    "compatibility": "兼容性", "infrastructure": "基础设施行为",
}
_WORKFLOW_FAMILIES = (
    ("会议流程", ("会议", "会务", "议程")),
    ("学习与培训流程", ("学习", "培训", "课程", "课件", "课时", "学员")),
    ("考试与测评", ("考试", "试卷", "试题", "题库", "测评", "考核")),
    ("用户与组织管理", ("用户", "组织", "部门", "人员管理", "账号")),
    ("内容发布", ("公告", "资讯", "新闻", "发布")),
    ("统计分析", ("报表", "统计", "分析", "可视化", "态势大屏")),
    ("数据导入导出", ("导入", "导出", "上传", "下载")),
    ("查询与检索", ("查询", "搜索", "检索")),
    ("任务与审批", ("任务", "审批", "待办")),
    ("业务配置", ("配置", "参数", "设置")),
)


def _text(requirement) -> str:
    return " ".join(str(getattr(requirement, key, "") or "") for key in ("title", "description"))


def _functional_scenario(requirement, theme: str) -> str:
    if theme != "functional_workflow":
        return _THEME_NAMES[theme]
    title = str(requirement.title or "")
    for scenario, terms in _WORKFLOW_FAMILIES:
        if any(term in title for term in terms):
            return scenario
    return _THEME_NAMES[theme]


def _theme(text: str) -> str:
    t = text.lower()
    if any(x in t for x in ("病毒库", "ips", "syslog", "防火墙", "提示词注入",
                            "敏感词审核", "攻击检测", "漏洞检测", "威胁检测",
                            "病毒查杀", "日志范式化", "策略路由", "终端风险")):
        return "authorization_security"
    if "cdn" in t:
        return "infrastructure"
    if any(x in t for x in ("不出域", "不得出域", "数据驻留", "外传")):
        return "data_residency"
    if any(x in t for x in ("权限", "授权", "越权", "访问控制", "加密", "审计", "安全")):
        return "authorization_security"
    if any(x in t for x in ("asr", "语音识别", "语音转写", "实时转写", "声纹", "转录文本")):
        return "speech_asr"
    if any(x in t for x in ("问答", "回答", "首响", "检索准确")):
        return "accuracy_quality" if any(x in t for x in ("准确", "正确", "命中")) else "ai_model"
    if any(x in t for x in ("并发", "在线用户", "吞吐", "qps", "tps")):
        return "concurrency"
    if any(x in t for x in ("响应", "时延", "延迟", "耗时", "首字")):
        return "latency"
    if any(x in t for x in ("知识库", "文档库", "文件", "数据接入", "数据交换", "数据同步")):
        return "knowledge_data"
    if any(x in t for x in ("文档生成", "报告生成", "纪要生成", "文档写作")):
        return "document_generation"
    if any(x in t for x in ("agent", "工作流", "编排", "自动化")):
        return "agent_workflow"
    if any(x in t for x in ("兼容", "国产化", "信创", "操作系统", "浏览器")):
        return "compatibility"
    if any(x in t for x in ("模型", "算法", "ai", "代码生成", "nl2sql",
                            "实体识别", "文案生成", "文案润色", "智能问数")):
        return "ai_model"
    if any(x in t for x in ("部署", "容灾", "可用性", "备份")):
        return "infrastructure"
    return "functional_workflow"


def _dimension(text: str, start: int, unit: str) -> tuple[str, str]:
    preceding = text[max(0, start - 26):start].lower()
    whole = text.lower()
    if "syslog" in whole:
        return "authorization_security", "日志接入容量"
    if ("病毒库" in whole or "ips" in whole) and "特征" in whole:
        return "authorization_security", "安全特征库规模"
    if "cdn" in whole and ("流量" in whole or "带宽" in whole):
        return "infrastructure", "CDN 流量容量"
    if any(x in whole for x in ("报告模板", "新闻稿模板")):
        return "document_generation", "文档模板数量"
    if any(x in preceding for x in ("asr", "语音识别", "转写")) or (unit in ("%", "％") and "asr" in whole):
        return "speech_asr", "语音识别准确性"
    if unit in ("%", "％") and any(x in whole for x in ("问答", "回答", "检索")):
        return "accuracy_quality", "知识问答准确性"
    # The nearest subject wins: a load condition may precede a page-latency
    # target in the same clause ("并发≤100 时，页面响应≤1.5秒").
    subjects = (
        ("concurrency", "并发用户", ("并发", "在线用户", "在线服务用户")),
        ("performance", "页面响应性能", ("页面", "网页")),
        ("latency", "API 响应性能", ("api", "接口")),
        ("latency", "首响性能", ("首响", "首字", "首次响应")),
        ("knowledge_data", "知识库文件规模", ("知识库文件", "专业知识文件", "知识文件")),
    )
    nearest = max(
        ((preceding.rfind(word), theme, scenario)
         for theme, scenario, words in subjects for word in words),
        default=(-1, "", ""),
    )
    if nearest[0] >= 0:
        return nearest[1], nearest[2]
    if ("知识库" in whole or "知识文件" in whole) and "文件" in whole and unit in ("个", "份", "条"):
        return "knowledge_data", "知识库文件规模"
    if "在线" in whole and "用户" in whole and unit in ("个", "人"):
        return "concurrency", "并发用户"
    if "报告" in whole and "token" in whole:
        return "document_generation", "文档生成"
    if unit in ("秒", "s", "ms", "毫秒") and any(x in whole for x in ("响应", "首响", "耗时")):
        return "latency", "响应性能"
    theme = _theme(text)
    return theme, _THEME_NAMES[theme]


def select_poc_eligible_requirements(requirements, authorized_integration_ids=()) -> tuple[list, dict[str, str]]:
    """Choose verifiable P0/P1 behavior, regardless of confirmation status."""
    authorized = set(authorized_integration_ids)
    selected = []
    excluded: dict[str, str] = {}
    for r in requirements:
        rid = str(r.id)
        title = str(r.title or "")
        text = _text(r)
        category = str(r.category or "")
        if r.status == "rejected":
            reason = "rejected"
        elif any(k in title for k in _COMMERCIAL) or re.search(r"(?:得|加)\s*\d+\s*分|否则\s*0\s*分", title):
            reason = "commercial_or_scored_preference"
        # Contract wording is context, not a commercial veto. A trial fault
        # count needs an agreed event definition before it is executable.
        elif ("试运行" in title and ("故障次数" in title or "故障率" in title)
              and re.search(r"\d+\s*次", text)
              and not re.search(r"(?:故障定义|故障计数口径|一次故障是指)", text)):
            reason = "technical_validation_pending_definition"
        elif any(k in title for k in _OPERATIONAL_SLA):
            reason = "operational_sla_not_poc"
        elif (any(k in title for k in _FORMAL_VALIDATION)
              and not (any(k.lower() in title.lower() for k in _POC_METRIC_SUBJECTS)
                       and (_METRIC_RE.search(title) or _POSTFIX_RE.search(title)))):
            reason = "formal_delivery_or_acceptance_not_poc"
        elif any(k in title for k in _CONTRACT_PROCESS):
            reason = "nontechnical_contract_or_process"
        elif category == "business" or (
            category == "compliance" and not any(k in title for k in
                                                ("不出域", "权限", "加密", "访问控制", "安全隔离"))
        ):
            reason = "non_poc_business_or_compliance"
        elif r.priority not in ("P0", "P1"):
            reason = "lower_priority_not_selected"
        elif (category == "integration" or any(k in title for k in _EXTERNAL_INTEGRATION)) and rid not in authorized:
            reason = "integration_pending_authorization"
        elif category == "constraint" and not any(k in text for k in _TECHNICAL):
            reason = "nontechnical_constraint"
        elif category == "non_functional" and not any(k in text for k in _TECHNICAL):
            reason = "nontechnical_service_metric"
        elif category not in ("functional", "non_functional", "constraint", "security", "integration", "compliance"):
            reason = "not_technical_behavior"
        else:
            selected.append(r)
            continue
        excluded[rid] = reason
    return selected, excluded


def _metrics(requirement, *, allow_quote: bool) -> list[tuple[str, str, str, str]]:
    """Extract comparator/value/unit from the narrowest available evidence."""
    sources = []
    if allow_quote:
        sources.append(str(requirement.source_quote or ""))
    sources.extend((str(requirement.title or ""), str(requirement.description or "")))
    for source in sources:
        found = []
        for segment_index, segment in enumerate(re.split(r"[；;]", source)):
            for regex in (_METRIC_RE, _POSTFIX_RE):
                for match in regex.finditer(segment):
                    op = _OPERATOR[match.group("op")]
                    unit = (match.group("unit") or "").replace("％", "%")
                    dim, scenario = _dimension(segment, match.start(), unit)
                    target = f"{op}{match.group('value')}{unit}"
                    if not unit and dim == "concurrency":
                        target += "（并发用户数）"
                    found.append((segment_index, match.start(), dim, scenario, target, segment))
        if found:
            return [(d, s, t, segment) for _, _, d, s, t, segment in sorted(set(found))]
    return []


def _key(scenario: str, metric: str, target: str) -> str:
    return hashlib.sha256(f"{scenario}\x1f{metric}\x1f{target}".encode()).hexdigest()


def _cases(requirements, integrations: list[dict], deployment: dict,
           grounded_ids: set[str]) -> list[dict]:
    grouped: dict[tuple[str, str, str], dict] = {}
    functional: dict[str, list] = defaultdict(list)
    for r in requirements:
        if r.category == "integration":
            continue  # Concrete targets come only from the authorized delivery scope.
        metrics = _metrics(r, allow_quote=r.id in grounded_ids)
        if not metrics:
            functional[_functional_scenario(r, _theme(_text(r)))].append(r)
            continue
        for theme, scenario, target, segment in metrics:
            if scenario == "语音识别准确性":
                for condition in ("安静环境", "嘈杂环境", "噪声环境"):
                    if condition in _text(r):
                        target = f"{condition}下，{target}"
                        break
            if scenario == "文档生成" and "token" in target.lower() and any(
                "token" not in other_target.lower()
                for _, _, other_target, other_segment in metrics if other_segment == segment
            ):
                # Input size is a condition of the generation-time metric.
                continue
            if scenario == "页面响应性能":
                load = [t for _, s, t, same_segment in metrics
                        if s == "并发用户" and same_segment == segment]
                if load:
                    target = f"{'；'.join(load)} 时，{target}"
            if scenario == "文档生成":
                size_condition = re.search(r"[（(]([^）)]*token[^）)]*)[）)]", segment, re.I)
                if size_condition and "token" not in target.lower():
                    condition_text = re.sub(r"\s+", " ", size_condition.group(1)).strip()
                    condition_text = re.sub(r"\s*([≤≥<>＜＞])\s*", r"\1", condition_text)
                    target = f"（{condition_text}）时，{target}"
            metric = scenario if theme != "knowledge_data" else "文件数量"
            identity = (scenario, metric, target)
            entry = grouped.setdefault(identity, {
                "scenario": scenario, "description": f"依据关联需求验证：{r.title}",
                "metric": metric, "target": target,
                "test_method": "按客户指标及其适用条件执行并记录实测结果",
                "related_requirement_ids": [], "target_basis": "customer_constraint"
                if r.id in grounded_ids else "requirement_statement",
            })
            if r.id not in entry["related_requirement_ids"]:
                entry["related_requirement_ids"].append(r.id)
    _RECOMMENDED_BASELINES: dict[str, tuple[str, str, str]] = {
        "权限隔离": (
            "越权文档泄露率",
            "= 0%（无权文档不可被召回、生成或引用）",
            "构造多角色账号与受限样本文件，执行直接提问、多轮诱导追问与引用核查，逐项留存测试截图与日志",
        ),
        "数据不出域": (
            "敏感数据外传检测结果",
            "0 次未授权外发（全链路留痕可审计）",
            "在网络抓包与审计日志监控下执行端到端问答与同步操作，核验数据流向与出站连接",
        ),
        "AI 能力": (
            "问答准确率 / 溯源率 / 无依据拒答率",
            "常见问题准确率 ≥ 85%，原文溯源可点开率 = 100%，无依据问题拒答率 ≥ 95%（推荐基线，待客户确认）",
            "选取 30-50 个典型业务问答与 10 个知识库外问题实测，由业务代表逐条复核结论、依据与原文链接",
        ),
        "知识与数据处理": (
            "文档解析成功率与变更同步时效",
            "多格式样本解析成功率 ≥ 95%，新增/修改/删除同步生效 ≤ 10 分钟（推荐基线，待客户确认）",
            "准备 Word/PDF/在线文档样本并依次执行新增、修改、删除，记录解析完整度与问答内容更新耗时",
        ),
        "功能流程": (
            "后台管理与反馈闭环通过率",
            "100% 核心场景闭环通过（范围配置、接入监控、过期清理、点赞/点踩/纠错处理）",
            "由管理员与试点员工按脚本逐项演练，记录操作结果与系统日志证据",
        ),
        "业务配置": (
            "范围边界与配置生效一致性",
            "100% 符合业务边界配置（仅限定范围内知识可检索，越界指令正确拒绝）",
            "调整知识范围并构造越界业务操作提问（如审批/下单/公网查询），验证边界控制与提示符合预期",
        ),
    }
    for scenario, rows in functional.items():
        if scenario == _THEME_NAMES["authorization_security"]:
            scenario = "权限隔离"
        if scenario == _THEME_NAMES["data_residency"]:
            scenario = "数据不出域"
        if scenario == _THEME_NAMES["infrastructure"] and deployment["topology"] != PENDING_CONFIRMATION:
            if any("私有化部署" in r.title for r in rows):
                scenario = "私有化部署验证"
        metric, target, method = _RECOMMENDED_BASELINES.get(
            scenario,
            (
                "核心功能验收通过率",
                "100% 关联需求验证通过（推荐基线，待客户确认）",
                "按关联需求逐项执行端到端演练，记录输入、输出、通过/失败状态及证据截图",
            ),
        )
        basis = "recommended_baseline" if scenario in _RECOMMENDED_BASELINES else "functional_acceptance"
        identity = (scenario, metric, target)
        grouped[identity] = {
            "scenario": scenario,
            "description": f"逐项验证关联需求（{len(rows)} 项）：" + "；".join(r.title for r in rows),
            "metric": metric,
            "target": target,
            "test_method": method,
            "related_requirement_ids": [r.id for r in rows],
            "target_basis": basis,
        }
    for item in integrations:
        scenario = f"集成读路径：{item['name']}"
        identity = (scenario, "功能验收结果", "通过（已授权读路径打通）")
        grouped[identity] = {
            "scenario": scenario,
            "description": f"验证已授权的 {item['name']} 读路径接入并可用",
            "metric": "功能验收结果", "target": "通过（已授权读路径打通）",
            "test_method": "在授权范围内联调并保存成功/失败证据",
            "related_requirement_ids": list(item["related_requirement_ids"]),
            "target_basis": "functional_acceptance",
        }
    cases = list(grouped.values())
    for case in cases:
        case["generated_key"] = _key(case["scenario"], case["metric"], case["target"])
    return cases


def poc_coverage_summary(requirements, test_cases: list[dict], excluded: dict[str, str]) -> dict:
    eligible = {str(r.id) for r in requirements} - set(excluded)
    covered = {str(rid) for case in test_cases for rid in case["related_requirement_ids"]}
    return {
        "eligible_requirements": len(eligible),
        "covered_eligible": len(eligible & covered),
        "uncovered_eligible_ids": sorted(eligible - covered),
        "excluded_by_reason": {reason: sum(v == reason for v in excluded.values())
                               for reason in sorted(set(excluded.values()))},
        "validation_dimensions": sorted({case["scenario"] for case in test_cases}),
    }


def generate_poc(project, requirements, blueprint, components, ai_design, risks,
                 *, ai_applicable: bool | None = None, customer_inputs=(),
                 clarifications=()) -> dict:
    deployment = build_deployment_basis(customer_inputs, requirements, clarifications)
    delivery_items = delivery_scoped_integrations(
        blueprint.key_integrations, requirements, customer_inputs
    ) if blueprint else []
    integrations = [
        {"name": item["name"], "purpose": item.get("purpose") or "",
         "scope": "只读（读路径打通）", "integration_scope": DELIVERY_SCOPE,
         "related_requirement_ids": list(item["related_requirement_ids"])}
        for item in delivery_items
    ]
    authorized = {rid for item in integrations for rid in item["related_requirement_ids"]}
    selected, excluded = select_poc_eligible_requirements(requirements, authorized)
    input_corpus = {
        str(getattr(item, "id", "") or ""): re.sub(r"\s+", "", getattr(item, "content", "") or "")
        for item in customer_inputs
    }
    grounded_ids = {
        str(r.id) for r in selected
        if getattr(r, "source_quote", None)
        and re.sub(r"\s+", "", r.source_quote) in input_corpus.get(
            str(getattr(r, "source_id", "") or ""), ""
        )
    }
    cases = _cases(selected, integrations, deployment, grounded_ids)
    themes = sorted({_theme(_text(r)) for r in selected})
    scope = [_THEME_NAMES[t] for t in themes]
    if integrations:
        scope.append("已授权集成读路径：" + "、".join(i["name"] for i in integrations))
    if not scope:
        scope = ["当前无可直接执行的技术验收项，待确认 PoC 范围"]
    topology = deployment["topology"]
    environment = (
        f"客户确认的部署形态：{topology}；PoC 环境须满足客户安全与数据边界要求。"
        if topology != PENDING_CONFIRMATION else
        "部署拓扑待确认；PoC 验证环境应满足已确认的安全/数据驻留约束。"
    )
    out_of_scope = ["商务、评分、合同及其他不可通过产品技术验证的需求不列为 PoC 用例。"]
    if ai_applicable is None:
        ai_applicable = bool(ai_design and ai_design.capabilities)
    if ai_applicable:
        capabilities = ai_design.capabilities if ai_design else []
        if "agent" not in capabilities:
            out_of_scope.append("未列入当前需求的 Agent 多步自动化")
        if "fine_tuning" not in capabilities:
            out_of_scope.append("未列入当前需求的模型微调")
    data = ["规划建议，非客户要求：从正式数据范围选取代表性 PoC 样本，具体抽样数量待确认。"]
    users = ["规划建议，非客户要求：试点用户及管理员名单与人数待确认。"]
    for case in cases:
        if case["scenario"] == "知识库文件规模":
            data.insert(0, f"客户要求：{case['scenario']} {case['target']}")
        if case["scenario"] == "并发用户" and "≥" in case["target"]:
            users.insert(0, f"客户要求：{case['scenario']} {case['target']}")
    return {
        "objective": "验证当前需求中的可执行技术行为及客户明确指标；每项测试均追溯到关联需求。",
        "scope": scope, "out_of_scope": out_of_scope, "environment": environment,
        "data": data, "users": users, "integrations": integrations,
        "test_cases": cases,
        "coverage_summary": poc_coverage_summary(requirements, cases, excluded),
    }
