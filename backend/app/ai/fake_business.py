"""显式可配置的业务 Fake；只模拟输出，不修改业务数据或调用网络。"""
import json
import os
import re


def reply(kind, messages):
    if os.environ.get("SP_FAKE_SCENARIO") != "qinglan":
        return None
    if kind == "requirement":
        from app.services.demo_scenarios import QINGLAN
        text = "\n".join(str(m.get("content", "")) for m in messages if m.get("role") == "user")
        source = re.search(r"id:([a-f0-9-]{36})", text)
        return json.dumps({"requirements": [{"title": title, "category": "constraint" if category == "business" else category,
                           "priority": "P1", "description": desc, "source_quote": desc,
                           "source_id": source[1] if source else None, "confidence": .95}
                          for title, category, desc in QINGLAN if desc in text]}, ensure_ascii=False)
    if kind == "solution":
        text = "\n".join(str(m.get("content", "")) for m in messages if m.get("role") == "user")
        rows = re.findall(r"^- (RQ-\d+) (.*?)（状态:.*?id:([^）]+)）\n  描述：([^\n]+)", text, re.M)
        records = [{"requirement_id": rid, "disposition": "non_component", "source_quote": desc,
                    "content": "待工程师补齐本条服务或资质承接" if any(x in title for x in ("SLA", "ISO", "CMMI")) else desc}
                   for code, title, rid, desc in rows]
        integrations = [{"name": "SSO统一身份认证平台", "purpose": "单点登录、退出、角色映射与联合测试", "scope": "delivery_scope", "related_requirement_ids": [rid]} for _, title, rid, _ in rows if "SSO" in title]
        integrations += [{"name": "数据交换平台", "purpose": "数据交换、接口鉴权、字段映射、失败重试、幂等与联合测试", "scope": "delivery_scope", "related_requirement_ids": [rid]} for _, title, rid, _ in rows if "数据交换" in title]
        return json.dumps({"business_goal": "青岚政务协同平台，统一事项受理与跨部门协同（Fake 模拟）", "design_principles": ["来源可追溯", "权限最小化"],
                           "solution_overview": "建设政务协同工作台、事项服务与集成适配层。服务与商务义务需逐需求核对。",
                           "key_integrations": integrations, "security_approach": "按角色控制访问，保留操作审计，接口采用身份鉴别与传输加密。",
                           "deployment_approach": "部署拓扑待客户确认，不默认云部署。", "ai_approach": "本演示使用Fake模拟生成，不作真实AI能力承诺。",
                           "key_assumptions": [], "open_decisions": ["部署拓扑待客户确认"],
                           "components": [{"name": "政务协同工作台", "type": "frontend", "description": "事项受理与跨部门任务协作界面", "related_requirement_ids": []}],
                           "requirement_dispositions": records}, ensure_ascii=False)
    if kind == "clarification":
        return '{"clarifications": []}'
    if kind == "review":
        # Fake Review 没有证明效力；真正的语义和来源门禁仍独立计算。
        return json.dumps({"overall_score": 80, "scores": {"requirement_coverage": 80, "security": 70, "delivery_feasibility": 75}, "summary": "Fake 模拟评审，仅用于验证操作流程；请以独立确定性门禁及人工核验为准。", "findings": []})
    if kind == "document":
        return """# 青岚政务协同平台技术方案（Fake 模拟）

## 项目背景和建设目标
建设政务协同工作台，支持事项受理和跨部门协作。本材料仅用于产品流程演示。

## 需求理解
逐条客户约束与承接在需求清单中保留，服务与商务条件不能由技术组件替代。

## 总体技术方案
建设政务协同工作台、事项服务与集成适配层。服务与商务义务需逐需求核对。

## 主要组件与集成架构
协同工作台提供事项界面；SSO统一身份认证平台承担单点登录、退出和角色映射。数据交换平台对接包含接口鉴权、字段映射、失败重试、幂等及联合测试。

## 安全与合规设计
按角色控制访问，保留操作审计，接口采用身份鉴别与传输加密。

## 部署及实施方案
部署拓扑待客户确认，不默认云部署。部署拓扑待客户确认。

## 运维服务和 SLA
具体服务时限按下方客户约束清单逐级承接，建立工单登记、计时、升级和值班安排，以服务记录验收。

## 关键商务与交付约束
资质由交付供应商提供证书核验，未核验前不声明持有。本演示使用Fake模拟生成，不作真实AI能力承诺。

## 待确认事项
部署拓扑待客户确认。

## 验收与交付说明
交付需求规格、架构设计、接口清单、测试报告、培训材料、运维手册和可编辑技术方案，以需求与证据逐项核对。
"""
    return None
