"""通用文本去重工具（澄清问题、需求标题共用，2026-09-15）。

单一实现源：澄清与需求两端的确定性兜底去重都走这里，避免两套阈值/规则漂移。

策略（与澄清侧实测一致）：
- normalize：去空白/标点、数字段统一为 #（"100并发"与"200并发"比较为同一形态）、小写。
  目标不是分析语义，而是把"换说法"还原到可比形态；深度换说法由 LLM 语义复核层处理。
- is_similar_text：归一化相等即判重；否则 difflib 字符相似度 >= 阈值。
  阈值 0.50 来自澄清场景实测：真实换说法重复对 0.51-0.74，不同维度 0.13-0.41。
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher

_NOISE = re.compile(r"[\s\u3000，。？、；：（）()【】\[\]「」『』“”\"'·—-]")
_DIGITS = re.compile(r"\d+")

DEFAULT_SIMILARITY_THRESHOLD = 0.50


def normalize_text(value: str) -> str:
    """Normalize text for comparison (whitespace/punct stripped, digits -> #)."""
    return _DIGITS.sub("#", _NOISE.sub("", value)).lower()


def is_similar_text(
    a: str, b: str, threshold: float = DEFAULT_SIMILARITY_THRESHOLD
) -> bool:
    """True when a repeats b (exact after normalization, or similar enough)."""
    na, nb = normalize_text(a), normalize_text(b)
    if not na or not nb:
        return na == nb
    if na == nb:
        return True
    return SequenceMatcher(None, na, nb).ratio() >= threshold
