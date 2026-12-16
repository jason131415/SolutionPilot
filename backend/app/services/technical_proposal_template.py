"""只使用项目已保存事实的技术方案模板，不编造选型、资质或实施日期。"""
from app.services.integration_scope import integration_scope_lines
from app.services.solution_semantics import MARKER, disposition_narrative, read_dispositions


def render(project, inputs, requirements, blueprint, components, clarifications, ai_design=None):
    bp = blueprint
    overview = (getattr(bp, "solution_overview", None) or "方案蓝图尚未建立，需补齐").split(MARKER)[0]
    landing = disposition_narrative(read_dispositions(getattr(bp, "solution_overview", None)), requirements)
    req_lines = "\n".join(f"- {r.code} {r.title}：{r.description or '正文待补充'}" for r in requirements if r.status != "rejected")
    codes = {str(getattr(r, "id", r.code)): r.code for r in requirements}
    comp_lines = "\n".join(f"- {c.name}：{c.description or c.responsibility or '职责待补充'}；关联需求：{', '.join(codes.get(i, '未知需求') for i in (getattr(c, "related_requirement_ids", None) or [])) or '未关联'}" for c in components)
    integrations = "\n".join("- " + line for line in integration_scope_lines(
        getattr(bp, "key_integrations", None) or [], set(codes), requirements, inputs))
    pending = [str(d) for d in (getattr(bp, "open_decisions", None) or [])]
    pending += [c.question for c in clarifications if c.status != "answered"]
    ai_lines = ""
    if ai_design:
        ai_lines = "\n\n## AI 能力决策与策略\n核心能力：" + "、".join(ai_design.capabilities or []) + "\n" + "\n".join(
            f"- {label}：{getattr(ai_design, field, None) or '待补充'}" for field, label in (
                ("model_strategy", "模型策略"), ("rag_strategy", "RAG策略"), ("agent_strategy", "智能体策略"),
                ("tool_strategy", "工具策略"), ("evaluation_strategy", "评估策略"), ("safety_strategy", "AI安全策略")))
    from app.services.proposal_diagram import snapshot
    architecture = snapshot(components, requirements, getattr(bp, "key_integrations", None) or [], str(getattr(project, "id", "")))
    details = "\n\n".join(f"### {c.name}\n职责与边界：{c.responsibility or c.description or '待设计复核'}\n\n技术选型：{c.technology or '待确认'}\n\n能力：{'；'.join(str(x) for x in (getattr(c, "capabilities", None) or [])) or '待补充'}\n\n需求依据：{', '.join(codes.get(i, '未知需求') for i in c.related_requirement_ids or []) or '未关联'}" for c in components)
    source_lines = "\n".join(f"- {r.code} | 来源 UUID {r.source_id or '未知'} | {r.source_quote or '原文未绑定'}" for r in requirements if r.status != "rejected")
    return f"""## 项目背景和建设目标
{project.background or '项目背景待客户补充'}

{project.goals or getattr(bp, 'business_goal', None) or '建设目标待客户确认'}

## 需求理解
以下为保存的客户需求；人工确认状态另由文档数据状态标明。
{req_lines or '尚无需求'}

## 总体技术方案
{overview}

## 总体逻辑架构图
{architecture}
本图按已保存组件及需求关联绘制，箭头为需求承接关系。系统间连接仅以下文已保存的集成记录为准，未确认的部署位置不在图中推断。

## 模块设计与技术选型
{details or '模块设计待补齐'}

## 主要组件与集成架构
{comp_lines or '组件设计待补充'}

{integrations or '尚无已保存集成'}

## 安全与合规设计
{getattr(bp, 'security_approach', None) or '安全与合规设计待补充'}

## 部署及实施方案
{getattr(bp, 'deployment_approach', None) or '部署与实施安排待客户确认'}

## 运维服务、SLA 与商务交付承接
以下仅列已保存并关联可信需求的非组件承接，未填写部分须在方案页补齐。
{landing or '尚无非组件承接记录'}

## 关键假设
{chr(10).join('- ' + str(x) for x in (getattr(bp, 'key_assumptions', None) or [])) or '无已记录假设'}

## 待确认事项
{chr(10).join('- ' + p for p in pending) or '无已记录待确认事项'}

## 验收与交付说明
按已确认需求及承接内容逐项核对，验收证据和交付清单须由项目负责人补齐。尚未生成的 PoC、交付计划及未执行的测试不作为完成证明。
## 实施核对与验收方法
先逐项确认需求来源、范围排除和部署条件，再根据组件关联编制配置、接口联调及测试清单。每项测试应记录输入、操作、预期结果、实测结果和证据路径；未实测项目保持待验证。SLA 按正文承接的响应、到场和解决时限分别验证，资质条件以有效证明材料核对，不能由软件功能测试替代。

事实一致性核验仅核对当前保存的数据；人工专业审查评估设计合理性、可实施性和风险；最终客户认可须另行记录。文档 verified 不等于客户验收通过。

## 需求依据与原始材料关联
{source_lines}
{ai_lines}
"""
