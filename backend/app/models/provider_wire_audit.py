"""IC-01/IC-04: audit rows for the bytes actually sent to the provider.

Deliberately separate from `agent_runs`:

* `agent_runs.input_context` is a *bounded convenience copy* (historically
  ``[:10000]``) taken before prompt fitting, so it cannot prove what reached
  the provider.
* `agent_runs.output` is likewise sliced at 20000 chars, and is overwritten in
  place by several agents (see review_agent / solution_agent), which is exactly
  how Run 04 lost the raw LLM review (EVIDENCE GAP G-1).

`wire_text` here is an unbounded Text and rows are append-only: nothing
rewrites them after the fact.
"""
import uuid
from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


def _uuid() -> str:
    return str(uuid.uuid4())


class ProviderWireAudit(Base):
    """One provider request, captured at the transport boundary."""

    __tablename__ = "provider_wire_audits"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    project_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    agent_run_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    agent_name: Mapped[str | None] = mapped_column(String(60), nullable=True)
    task: Mapped[str | None] = mapped_column(Text, nullable=True)
    # e.g. "initial" | "continuation" | "schema_repair" | "document"
    purpose: Mapped[str | None] = mapped_column(String(64), nullable=True)
    model: Mapped[str | None] = mapped_column(String(100), nullable=True)
    stream: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False,
                                         server_default="false")
    continuation_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0,
                                                    server_default="0")

    # ---- the proof itself ----
    # sha256 of the exact serialized request body.
    wire_sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    wire_chars: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    wire_estimate_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    message_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    message_sha256: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    message_chars: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    # Non-empty => BaseAgent._fit_prompt cut the assembled context, so the
    # provider did NOT see all of it. Readers must not treat intake as full.
    truncation_note: Mapped[str] = mapped_column(Text, nullable=False, default="",
                                                 server_default="")
    # Full serialized body, unbounded. NULL when wire_audit_store_text=false,
    # in which case membership cannot be re-verified offline.
    wire_text: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


def persist_wire_records(db, records, *, agent_run_id: str | None = None,
                         store_text: bool = True) -> list[ProviderWireAudit]:
    """Append captured wire records for one operation.

    Called by BaseAgent after the AgentRun row exists, so every request made
    during that run is attributable. Rows are never updated afterwards.
    """
    rows: list[ProviderWireAudit] = []
    for record in records:
        row = ProviderWireAudit(
            project_id=record.project_id,
            agent_run_id=record.agent_run_id or agent_run_id,
            agent_name=record.agent_name or None,
            task=record.task or None,
            purpose=record.purpose or None,
            model=record.model or None,
            stream=record.stream,
            continuation_index=record.continuation_index,
            wire_sha256=record.wire_sha256,
            wire_chars=record.wire_chars,
            wire_estimate_tokens=record.wire_estimate_tokens,
            message_count=record.message_count,
            message_sha256=list(record.message_sha256),
            message_chars=list(record.message_chars),
            truncation_note=record.truncation_note or "",
            wire_text=record.wire_text if store_text else None,
            created_at=datetime.now(timezone.utc),
        )
        db.add(row)
        rows.append(row)
    if rows:
        db.commit()
    return rows
