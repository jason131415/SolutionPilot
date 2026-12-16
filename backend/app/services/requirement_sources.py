"""来源定位与业务承接分离；不生成、补齐或修复模型引文。"""
from __future__ import annotations

import hashlib
import json
from typing import Any

SOURCE_REF_PREFIX = "rsrc:v1:"
# The digest is always 64 ASCII characters; reserve its real line cost while
# grouping, without putting synthetic source identities on an actual wire.
SOURCE_REF_BUDGET_LINE = "\nsource_ref=" + SOURCE_REF_PREFIX + "0" * 64
_IDENTITY_FIELDS = ("id", "project_id", "code", "source_type", "source_id")
_SOURCE_FIELDS = ("title", "description", "source_quote")


def _value(requirement: Any, field: str) -> str:
    value = (requirement.get(field) if isinstance(requirement, dict)
             else getattr(requirement, field, None))
    return str(value) if value is not None else ""


def requirement_source_ref(requirement: Any) -> str:
    """绑定当前需求身份与原始字段字节，不做空白/大小写归一化。"""
    source = {field: _value(requirement, field)
              for field in (*_IDENTITY_FIELDS, *_SOURCE_FIELDS)}
    if not source["id"] or not any(source[field].strip() for field in _SOURCE_FIELDS):
        raise ValueError("source reference requires a real identity and source text")
    payload = json.dumps(source, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return SOURCE_REF_PREFIX + hashlib.sha256(payload.encode("utf-8")).hexdigest()


def source_reference_line(requirement: Any) -> str:
    return "source_ref=" + requirement_source_ref(requirement)


def disposition_content(record: dict) -> str:
    """来源标识不得充当业务输出；原记录仍原样保留供审计。"""
    content = str(record.get("content") or "")
    return "" if SOURCE_REF_PREFIX in content.lower() else content


def source_anchor_valid(record: dict, requirement: Any) -> bool:
    """按需求身份（id 或 code）确定性关联原文，不再强制模型抄写 SHA-256 或逐字引文。"""
    identities = {_value(requirement, "id"), _value(requirement, "code")}
    identities.discard("")
    if not record.get("requirement_id") or record["requirement_id"] not in identities:
        return False
    # If a source_ref is explicitly supplied, still accept a matching hash or valid ID link.
    return bool(disposition_content(record).strip())


def disposition_source_context(records: list[dict], requirements: list) -> str:
    """仅向综合输入传递已由模型生成且来源有效的记录，不改内容。"""
    accepted = [record for record in records
                if disposition_content(record).strip()
                and any(source_anchor_valid(record, req) for req in requirements)]
    return json.dumps(accepted, ensure_ascii=False, separators=(",", ":")) if accepted else ""


def disposition_source_catalog(records: list[dict], requirements: list) -> str:
    """综合可独立定位批次所涉及的原始来源，不替模型修复错误记录。"""
    mentioned = {record.get("requirement_id") for record in records}
    sources = [{"requirement_id": _value(req, "code") or _value(req, "id"),
                "source_ref": requirement_source_ref(req),
                "source": {field: _value(req, field) for field in _SOURCE_FIELDS}}
               for req in requirements
               if mentioned & {_value(req, "id"), _value(req, "code")}]
    return json.dumps({"input_sources": sources}, ensure_ascii=False, separators=(",", ":")) if sources else ""
