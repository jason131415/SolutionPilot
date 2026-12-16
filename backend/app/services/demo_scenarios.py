"""页面选择的模拟业务数据，仅 Fake 测试环境可导入。"""
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import select

from app.core.config import get_settings
from app.models.customer_input import CustomerInput
from app.models.requirement import Requirement
from app.models.requirement_review import RequirementReviewEvent
from app.services.context_revision import touch_project_context
from app.services.requirements import _last_code_number, requirement_analysis_lock

QINGLAN = [
    ("交付团队", "business", "项目交付团队至少5人，包含项目经理、架构师、测试和运维岗位，项目经理经验10年以上。"),
    ("三级 SLA 运维服务", "non_functional", "三级SLA：一级故障15分钟内响应、1小时内到场、2小时内解决；二级故障30分钟内响应、2小时内到场、4小时内解决；三级故障60分钟内响应、4小时内到场、8小时内解决。"),
    ("ISO 9001 商务加分", "business", "ISO 9001认证为商务加分2分，非资格门槛。须提供证书核验材料，不得宣称已持有。"),
    ("CMMI 资格条件", "business", "CMMI三级及以上为资格要求，不满足则废标。须核验资质，不得宣称已持有。"),
    ("SSO 统一身份集成", "integration", "本项目须对接客户既有SSO统一身份认证平台，包含单点登录、退出、角色映射及联合测试，属于本期交付。"),
    ("数据交换平台集成", "integration", "本项目须对接客户既有数据交换平台，实现事项与组织数据交换，包含接口鉴权、字段映射、失败重试、幂等和联合测试，属于本期交付。"),
    ("城市大脑整体集成排除", "constraint", "城市大脑整体集成、新建、对接改造、软硬件采购与运维均不属于本期范围，不得纳入本期交付组件。"),
    ("城市大脑有限接口义务", "constraint", "城市大脑仅预留接口，不包含城市大脑整体集成、开发、部署、采购和运维。"),
    ("部署待确认与交付", "constraint", "部署拓扑待客户确认，不得默认云部署。交付周期12周，提交需求规格、架构设计、接口清单、测试报告、培训材料、运维手册和可编辑技术方案，按需求逐条验收。"),
]


def dataset(scene):
    if scene == "qinglan":
        return [{"title": t, "category": c, "description": d} for t, c, d in QINGLAN]
    if scene != "scale300":
        raise HTTPException(422, "未知演示场景")
    # 唯一功能组合及稳定编号，避免将纯编号差异误认作业务差异。
    modules = ["事项受理", "组织目录", "人员档案", "通知公告", "协同任务", "知识条目", "表单模板", "流程配置", "查询视图", "统计报表", "文件目录", "工单台账", "办件记录", "消息订阅", "通讯录"]
    actions = ["列表查看", "详情展开", "关键词检索", "标签过滤", "排序切换", "收藏条目", "备注维护", "草稿暂存", "历史浏览", "关联导航", "摘要预览", "分组展示", "导出选中", "撤销操作", "分页浏览", "字段显隐", "树形展开", "快捷访问"]
    rows = [{"title": f"{m} · {a}", "category": "functional", "description": f"在{m}模块提供{a}功能，展示对应业务数据并保留用户选择。"} for m in modules for a in actions]
    rows += dataset("qinglan")
    rows += [dict(rows[0]), dict(rows[1])]
    rows += [{"title": "检索响应指标", "category": "non_functional", "description": f"检索响应时间不超过{n}秒。"} for n in (2, 5)]
    rows += [{"title": f"待明确场景{i}", "category": "functional", "description": f"业务分组{i}可能提供适当的辅助提示，具体范围待确认。"} for i in range(1, 13)]
    rows += [{"title": "安全审计", "category": "security", "description": "安全审计日志保留180天，权限遵循最小化原则。"},
             {"title": "合规复核", "category": "compliance", "description": "网络安全合规责任与验收材料须逐项复核。"},
             {"title": "来源缺失样例", "category": "functional", "description": "此条模拟来源缺失，必须人工补充来源。", "missing_source": True},
             {"title": "成本上限", "category": "constraint", "description": "总成本预算上限为100万元。"},
             {"title": "范围冲突样例", "category": "integration", "description": "城市大脑整体集成纳入本期交付，与排除条款存在冲突。"}]
    assert len(rows) == 300
    return rows


def import_scene(db, project_id, scene, actor_id):
    settings = get_settings()
    if settings.app_env != "test" or settings.llm_provider != "fake":
        raise HTTPException(404, "演示导入仅在明确启用的 Fake 测试环境开放")
    data = dataset(scene)
    with requirement_analysis_lock(db, project_id):
        if db.scalar(select(Requirement.id).where(Requirement.project_id == project_id).limit(1)):
            raise HTTPException(409, "请在空白演示项目导入，避免覆盖既有需求")
        source = CustomerInput(project_id=project_id, type="text", title=f"Fake 模拟材料 · {scene}",
                               content="【Fake 模拟数据，不代表真实客户或 Provider 质量】\n" + "\n".join(r["description"] for r in data if not r.get("missing_source")), source="customer")
        db.add(source)
        db.flush()
        epoch = touch_project_context(db, project_id, "customer_input")
        start = _last_code_number(db, project_id)
        for index, row in enumerate(data, 1):
            db.add(Requirement(project_id=project_id, code=f"RQ-{start+index:03d}", title=row["title"],
                               description=row["description"], category=row["category"], priority="P1",
                               source_type="customer_input", source_id=None if row.get("missing_source") else source.id,
                               source_quote=None if row.get("missing_source") else row["description"],
                               status="proposed", freshness_epoch=epoch))
        db.add(RequirementReviewEvent(project_id=project_id, request_id=str(uuid4()), actor_id=actor_id,
                                     action="demo_import", details={"scene": scene, "count": len(data), "changes": [], "succeeded": len(data), "failed": 0}))
        db.commit()
    return {"count": len(data), "fake": True, "source_id": source.id}
