# -*- coding: utf-8 -*-
"""Shared project seeding for the B2-R4 Final Proof Contract suites (C-01/C-02/C-03).

All suites run against a REAL backend (SolutionAgent / ContextDigestAgent /
ContextRollupAgent / ledger_proof / integrity_status) with ONLY the LLM
provider replaced — see ``b2r4_fake_provider.py``.
"""
from __future__ import annotations

import uuid

from app.models.clarification import Clarification
from app.models.customer_input import CustomerInput
from app.models.project import Project
from app.models.requirement import Requirement
from app.models.risk import Risk


TITLES = [
    ("安全", "等保三级整改与数据加密"),
    ("SLA", "一级故障 10 分钟内响应、30 分钟到场"),
    ("团队", "项目团队不少于 17 人，项目经理须具备 PMP 证书"),
    ("集成", "与统一身份认证平台 SSO 对接"),
    ("数据", "历史数据迁移与备份策略"),
    ("算力", "GPU 算力集群与容器部署"),
    ("模型", "大模型推理服务与知识库"),
    ("合规", "满足信创与国产化合规要求"),
]

RFP_TEXT = (
    "客户招标要求：本项目为政务服务平台建设，要求私有化部署。"
    "平台需与统一身份认证平台对接实现 SSO 单点登录。"
    "项目团队不少于 17 人，项目经理须具备 PMP 证书。"
    "一级故障 10 分钟内响应、30 分钟到场。"
    "系统需满足等保三级要求，并满足信创与国产化合规要求。"
    "GPU 算力集群与容器部署。历史数据需迁移并建立备份策略。"
    "大模型推理服务与知识库。资源实际物理位置以客户确认结果为准。"
)


def _add_requirement(db, project_id: str, i: int) -> Requirement:
    prefix, title = TITLES[i % len(TITLES)]
    req = Requirement(
        id=str(uuid.uuid4()),
        project_id=project_id,
        code=f"RQ-{i:04d}",
        title=f"{prefix}要求 {i}",
        description=f"{title}（第 {i} 条，用于验证全文分批进入 Provider）",
        category="functional",
        priority="P0" if i % 3 == 0 else ("P1" if i % 3 == 1 else "P2"),
        source_type="manual",
        status="proposed",
    )
    db.add(req)
    return req


def seed_project(db, *, requirement_count: int = 60,
                 customer_input_chars: int = 0) -> tuple[str, list[Requirement]]:
    """Seed a fresh project. Returns (project_id, requirements)."""
    project = Project(
        id=str(uuid.uuid4()),
        name=f"BC-{uuid.uuid4().hex[:8]}",
        customer="某政务客户",
        industry="政务",
        background="客户提供招标文件与既有系统说明。",
        goals=(
            "建设统一政务服务平台，客户要求私有化部署；"
            "资源物理位置尚未确定，以客户确认结果为准。"
        ),
    )
    db.add(project)
    db.flush()
    db.add(CustomerInput(
        project_id=project.id, type="text", title="招标文件",
        content=RFP_TEXT, source="customer",
    ))
    db.add(Clarification(
        project_id=project.id,
        question="部署形态是否要求私有化？",
        answer="是，要求私有化部署；物理位置后续确认。",
        priority="high", status="answered",
    ))
    db.add(Risk(
        project_id=project.id,
        title="供应商交付周期风险",
        description="客户要求严格交付里程碑。",
        category="schedule", severity="high", status="open",
    ))
    if customer_input_chars > 0:
        # A single oversized customer input drives needs_segmentation()
        # (INLINE_SECTION_BUDGETS.customer_inputs == 4000) and then chunking
        # (CHUNK_CHAR_BUDGETS.customer_inputs == 12000).
        long_text = (
            "招标文件长文：\n"
            + "本平台需覆盖以下完整业务要求（全文分段验证材料）。" * 1
            + "\n" + ("细分条目内容，用于验证全文 wire 证明：需求承接、权限矩阵、"
                      "数据字典、接口清单、部署拓扑、监控指标、备份恢复、演练记录。"
                      "每条均需在最终方案中体现。\n" * (customer_input_chars // 90))
        )
        db.add(CustomerInput(
            project_id=project.id, type="text", title="招标文件长文",
            content=long_text[:customer_input_chars], source="customer",
        ))
    db.flush()
    reqs = [_add_requirement(db, project.id, i) for i in range(requirement_count)]
    db.commit()
    return project.id, reqs


def seed_project_long_input(db) -> tuple[str, list[Requirement]]:
    """A project whose customer inputs exceed one chunk (=> 2+ segments + rollup)."""
    return seed_project(db, requirement_count=60, customer_input_chars=26000)
