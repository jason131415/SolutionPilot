"""生成与人工编辑共用的需求承接契约。

服务端按 requirement_id（RQ 编号或 UUID）确定性关联需求原文，不再强制
大模型抄写 64 位 SHA-256 哈希或严格二选一引文。
"""
from pydantic import BaseModel, Field, model_serializer, model_validator


class SourceLinkedContent(BaseModel):
    requirement_id: str = Field(min_length=1)
    source_quote: str | None = None
    source_ref: str | None = None
    content: str = Field(min_length=1)

    @model_validator(mode="after")
    def normalize_optional_anchors(self):
        if self.source_quote is not None and not self.source_quote.strip():
            self.source_quote = None
        if self.source_ref is not None and not self.source_ref.strip():
            self.source_ref = None
        return self

    @model_serializer(mode="wrap")
    def serialize_source_anchor(self, handler):
        data = handler(self)
        for field in ("source_quote", "source_ref"):
            if data.get(field) is None:
                data.pop(field, None)
        return data
