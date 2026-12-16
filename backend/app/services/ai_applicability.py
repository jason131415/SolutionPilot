"""AI Applicability Gate (RC4-B1 P0-Q1).

Why this module exists
----------------------
The RC4-B1 formal rerun exposed a scope-drift failure: the Solution Blueprint
correctly concluded that the procurement project did **not** ask for AI
capability, yet the AI Design step still emitted a project-level LLM / RAG /
Agent / Tool / Embedding / Rerank / multi-model design. The cause was
mechanical: ``ai_design.generate_ai_design`` appended ``"llm"`` to the
capability list unconditionally and always produced model / RAG / agent /
tool / evaluation strategies, so *every* project — including a pure data
exchange and migration programme — received an AI architecture. SolutionPilot
being an AI product (or a library of AI templates, or "we might add AI
later") is not customer evidence.

The gate answers one question from project facts only:

    Does this project require AI capability?

Decision inputs (in strength order)
-----------------------------------
1. Requirement titles + descriptions (the confirmed/structured ask).
2. Raw customer input content (the original material).
3. Project goals / background (human-entered project framing).

Explicitly **not** inputs: SolutionPilot's own capabilities, generic
templates, default agent abilities, or "could be extended later".

Deriving AI from Web APIs, ordinary automation, data processing, workflow, an
integration bus or a confidentiality requirement is forbidden — those are
plain enterprise-IT signals and they are absent from the signal vocabulary
below. ``test_ai_applicability.py`` pins that down.

Output
------
``AIApplicability`` carries ``applicable`` (yes/no), a human-readable
``reason`` and the ``evidence`` that drove the decision, so both the API
payload and the UI can explain *why* — the P0-Q1 requirement that applicability
must be explainable.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# ---------------------------------------------------------------------------
# Positive signals: vocabulary that only appears when a customer genuinely asks
# for AI capability. Grouped by capability family so the reason string can name
# the family that fired.
#
# Deliberately absent (they are NOT AI evidence): 自动化, 工作流, 流程,
# 数据处理, 数据交换, 集成, Web API, 接口, 保密, 权限, 报表, 可视化, 大屏.
# ---------------------------------------------------------------------------
AI_SIGNAL_GROUPS: dict[str, list[str]] = {
    "生成式/大模型": [
        "人工智能", "AI能力", "AI 能力", "机器学习", "深度学习", "神经网络",
        "大模型", "大语言模型", "语言模型", "LLM", "生成式", "AIGC",
        "GPT", "提示词",
    ],
    "知识问答/检索增强": [
        "知识问答", "智能问答", "问答系统", "文档问答", "知识库问答",
        "对话机器人", "聊天机器人", "智能客服", "客服机器人", "智能助手",
        "知识助手", "检索增强", "RAG", "语义检索", "语义搜索",
        "智能检索", "向量检索", "向量数据库", "embedding", "向量化",
        "重排", "rerank", "语料",
    ],
    "智能体/编排": [
        "智能体", "Agent", "多智能体", "模型编排", "自主决策",
    ],
    "视觉/语音感知": [
        "OCR", "文字识别", "光学字符识别", "图像识别", "视觉识别",
        "人脸识别", "视频分析", "目标检测", "语音识别", "语音合成",
        "语音转写", "智能识别",
    ],
    "预测/推荐/分类模型": [
        "预测模型", "推荐算法", "智能推荐", "个性化推荐", "智能分类",
        "文本分类", "情感分析", "异常识别模型", "模型训练", "模型微调",
        "模型推理", "模型服务", "算法模型", "智能算法",
    ],
    "自然语言处理": [
        "自然语言处理", "NLP", "机器翻译", "命名实体识别", "实体抽取",
    ],
}

# Negation guard: an AI term that is explicitly dismissed ("本项目不涉及人工
# 智能") must not be counted as demand. The check looks at the text immediately
# preceding the match.
_NEGATION_PREFIXES = [
    "不涉及", "不包含", "不包括", "不需要", "不含", "不要求", "无须", "无需",
    "未涉及", "未包含", "未要求", "未使用", "未采用", "暂不", "不采用",
    "no ", "not ", "without ",
]
_NEGATION_WINDOW = 12


@dataclass
class AIApplicability:
    """Outcome of the gate. `evidence` explains a yes, `negative_evidence`
    (when empty) explains a no."""

    applicable: bool
    reason: str
    evidence: list[str] = field(default_factory=list)
    negative_evidence: list[str] = field(default_factory=list)

    @property
    def not_applicable_text(self) -> str:
        return "不适用（N/A）"


def _is_negated(text: str, index: int) -> bool:
    start = max(0, index - _NEGATION_WINDOW)
    window = text[start:index]
    return any(prefix in window for prefix in _NEGATION_PREFIXES)


def _scan(text: str) -> list[tuple[str, str]]:
    """Return (group, term) matches in `text`, skipping negated occurrences."""
    if not text:
        return []
    lowered = text.lower()
    hits: list[tuple[str, str]] = []
    for group, terms in AI_SIGNAL_GROUPS.items():
        for term in terms:
            needle = term.lower()
            start = 0
            while True:
                idx = lowered.find(needle, start)
                if idx < 0:
                    break
                if not _is_negated(text, idx):
                    hits.append((group, term))
                    break
                start = idx + len(needle)
    return hits


def scan_ai_signals(text: str) -> list[tuple[str, str]]:
    """Public wrapper over the signal scanner (group, term) pairs."""
    return _scan(text)


def _requirement_text(req) -> str:
    return f"{req.title or ''}\n{req.description or ''}"


def assess_ai_applicability(project, requirements, inputs) -> AIApplicability:
    """Decide whether the project requires AI capability, from project facts.

    Requirement evidence outranks raw-input evidence: a requirement is the
    structured, confirmed ask, raw input is the material it came from. Both are
    admissible; the reason string records which one fired.
    """
    requirement_hits: dict[str, set[str]] = {}
    for req in requirements:
        hits = _scan(_requirement_text(req))
        if hits:
            requirement_hits[req.code] = {group for group, _ in hits}

    if requirement_hits:
        groups = sorted({g for gs in requirement_hits.values() for g in gs})
        codes = sorted(requirement_hits)
        return AIApplicability(
            applicable=True,
            reason=(
                f"AI 适用：已识别需求中明确要求 {('、'.join(groups))} 类 AI 能力"
                f"（依据 {'、'.join(codes[:5])}"
                f"{' 等' if len(codes) > 5 else ''}），AI Design 按需求生成。"
            ),
            evidence=[
                f"{code}：{'、'.join(sorted(groups))}"
                for code, groups in sorted(requirement_hits.items())
            ],
        )

    input_hits: list[str] = []
    for item in inputs:
        hits = _scan(item.content or "")
        if hits:
            terms = sorted({term for _, term in hits})
            input_hits.append(f"[{item.title}] {'、'.join(terms[:5])}")

    if input_hits:
        all_terms = sorted({term for item in inputs for _, term in _scan(item.content or "")})
        return AIApplicability(
            applicable=True,
            reason=(
                "AI 适用：客户原始材料中明确提及 AI 能力要求"
                f"（{'、'.join(all_terms[:6])}），AI Design 按材料生成。"
            ),
            evidence=input_hits[:5],
        )

    extra = f"{project.goals or ''}\n{project.background or ''}" if project else ""
    goal_hits = _scan(extra)
    if goal_hits:
        terms = sorted({term for _, term in goal_hits})
        return AIApplicability(
            applicable=True,
            reason=f"AI 适用：项目目标中明确要求 AI 能力（{'、'.join(terms[:6])}）。",
            evidence=[f"项目目标：{'、'.join(terms[:6])}"],
        )

    return AIApplicability(
        applicable=False,
        reason=(
            "AI 不适用：已识别需求、客户原始材料与项目目标中均未出现任何 AI 能力要求。"
            "数据交换、集成、自动化、数据处理、权限与保密等常规企业 IT 要求不构成 AI 需求，"
            "因此不生成项目级 LLM/RAG/Agent 设计。"
        ),
        negative_evidence=[
            f"已检查 {len(requirements)} 条需求、{len(inputs)} 份客户材料与项目目标，均无 AI 能力信号。"
        ],
    )


def resolve_ai_terms(text: str) -> list[str]:
    """Terms from the AI vocabulary that appear in `text` (evidence lookup)."""
    return sorted({term for _, term in _scan(text)})


def ai_terms_in(texts) -> set[str]:
    """Set of AI vocabulary terms present in any of `texts` (grounding checks)."""
    found: set[str] = set()
    for text in texts:
        found.update(resolve_ai_terms(text or ""))
    return found


_AI_TOKEN_RE = re.compile(
    r"(?i)\b(?:RAG|LLM|LLMs|Embedding|Embeddings|Rerank|Agent|Agents|MCP|"
    r"Vector\s*DB|Vector\s*Database|Prompt\s*Engineering|Fine-?tuning|OCR)\b"
)


def ai_tokens_in(text: str) -> set[str]:
    """Latin-script AI tokens (RAG / LLM / Embedding …) present in `text`.

    Used by delivery-scope grounding checks: these tokens are the fingerprints
    of the generic AI template and must never appear in the delivery plan of a
    project whose material never mentioned them.
    """
    return {m.group(0) for m in _AI_TOKEN_RE.finditer(text or "")}
