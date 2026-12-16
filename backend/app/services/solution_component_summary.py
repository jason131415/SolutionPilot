"""Lossless factoring of repeated component text; never repairs model output."""
from collections import Counter
import json
import re
import string
from typing import Any

from app.agents.base_agent import estimate_tokens

FORMAT = "component-summary/shared-text-v1"
FIELDS = ("name", "type", "related_requirement_ids", "description", "responsibility", "capabilities", "purpose")
TEXT_FIELDS = ("description", "responsibility", "capabilities", "purpose")
PARTS = re.compile(r"([\n\r，,。；;：（）()｜|])")
NUMERIC_PARTS = re.compile(r"([0-9]+)")
ALPHABET = string.ascii_letters + string.digits


def _strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [text for item in value for text in _strings(item)]
    return []


def _map_strings(value: Any, convert):
    if isinstance(value, str):
        return convert(value)
    if isinstance(value, list):
        return [_map_strings(item, convert) for item in value]
    return value


def expand_component_summary(payload: str, *, global_context: str | None = None) -> list[dict]:
    """仅对发送前的数据做恢复校验，不接受或修补模型响应。"""
    data = json.loads(payload)
    if isinstance(data, list):
        return data
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise ValueError("unknown component summary format")
    refs = data["references"]
    external = data.get("external_references", {})
    delimiter = data["reference_delimiter"]
    pattern = re.compile(re.escape(delimiter) + r"[A-Za-z0-9]+" + re.escape(delimiter))
    memo: dict[str, str] = {}
    active: set[str] = set()

    def expand(text):
        def substitute(match):
            key = match.group()
            if key in external:
                if external[key] != "全局业务上下文" or global_context is None:
                    raise ValueError("missing original global component context")
                return global_context
            if key not in refs or key in active:
                raise ValueError("invalid or cyclic component text reference")
            if key not in memo:
                active.add(key)
                memo[key] = expand(refs[key])
                active.remove(key)
            return memo[key]
        return pattern.sub(substitute, text)

    return [{key: _map_strings(value, expand) if key in TEXT_FIELDS else value
             for key, value in row.items()} for row in data["components"]]


def render_component_summary(fragments: list[list[dict]], *, token_budget: int = 30000,
                             reserved_text: str = "", global_context: str = "") -> str:
    rows = [{key: component.get(key) for key in FIELDS}
            for fragment in fragments for component in fragment]
    plain = json.dumps(rows, ensure_ascii=False)
    if estimate_tokens(plain) <= token_budget:
        return plain
    original_text = reserved_text + global_context + plain
    delimiter = "@"
    while re.search(re.escape(delimiter) + r"[A-Za-z0-9]+" + re.escape(delimiter), original_text):
        delimiter += "@"
    references: dict[str, str] = {}
    reverse: dict[str, str] = {}
    external: dict[str, str] = {}
    next_index = 0

    def next_key():
        nonlocal next_index
        number = next_index
        next_index += 1
        name = ""
        while True:
            name = ALPHABET[number % 62] + name
            number = number // 62 - 1
            if number < 0:
                return delimiter + name + delimiter

    def intern(text):
        if text not in reverse:
            key = next_key()
            references[key] = text
            reverse[text] = key
        return reverse[text]

    working = rows
    texts = [text for row in rows for key in TEXT_FIELDS for text in _strings(row[key])]
    if len(global_context) >= 64 and any(global_context in text for text in texts):
        key = next_key()
        external[key] = "全局业务上下文"
        working = [{field: _map_strings(value, lambda text: text.replace(global_context, key))
                    if field in TEXT_FIELDS else value for field, value in row.items()} for row in rows]
    texts = [text for row in working for key in TEXT_FIELDS for text in _strings(row[key])]
    # Numbered requirements often repeat complete wording around a changing
    # ordinal. Share those verbatim spans before punctuation factoring, while
    # retaining every number and source identifier exactly.
    numeric_counts = Counter(part for text in texts for part in NUMERIC_PARTS.split(text)
                             if len(part) >= 8)
    numeric_shared = {part for part, count in numeric_counts.items()
                      if count > 1 and (count - 1) * estimate_tokens(part) > count * 1.25 + 5}
    working = [{key: _map_strings(value, lambda text: "".join(
        intern(part) if part in numeric_shared else part for part in NUMERIC_PARTS.split(text)))
        if key in TEXT_FIELDS else value for key, value in row.items()} for row in working]
    texts = [text for row in working for key in TEXT_FIELDS for text in _strings(row[key])]
    counts = Counter(part for text in texts for part in PARTS.split(text) if len(part) >= 2)
    shared = {part for part, count in counts.items()
              if count > 1 and (count - 1) * estimate_tokens(part) > count * 1.25 + 5}
    encoded = [{key: _map_strings(value, lambda text: "".join(
        intern(part) if part in shared else part for part in PARTS.split(text)))
        if key in TEXT_FIELDS else value for key, value in row.items()} for row in working]
    counts = Counter(line for row in encoded for key in TEXT_FIELDS
                     for text in _strings(row[key]) for line in text.split("\n") if len(line) >= 12)
    shared_lines = {line for line, count in counts.items()
                    if count > 1 and (count - 1) * estimate_tokens(line) > count * 1.25 + 5}
    for row in encoded:
        for key in TEXT_FIELDS:
            row[key] = _map_strings(row[key], lambda text: "\n".join(
                intern(line) if line in shared_lines else line for line in text.split("\n")))
    payload = json.dumps({"format": FORMAT, "reference_delimiter": delimiter,
                          "references": references, "external_references": external, "components": encoded},
                         ensure_ascii=False, separators=(",", ":"))
    if expand_component_summary(payload, global_context=global_context) != rows:
        raise ValueError("component summary lost generated content")
    return payload if estimate_tokens(payload) < estimate_tokens(plain) else plain


def response_contains_summary_reference(summary: str, response: dict) -> bool:
    data = json.loads(summary)
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        return False
    delimiter = re.escape(data["reference_delimiter"])
    return bool(re.search(delimiter + r"[A-Za-z0-9]+" + delimiter,
                          json.dumps(response, ensure_ascii=False)))
