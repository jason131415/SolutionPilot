"""IC-04: raw provider output preserved outside the AgentRun slice limits.

Run 04 lost the Review agent's raw LLM JSON: `review_agent.py` overwrote
`AgentRun.output` with a one-line rejection reason, so the original — the only
thing that could show whether finding[4] was missing a reference or merely
formatted one — was gone (EVIDENCE GAP G-1).

Two hard limits made that loss unrecoverable:

* `AgentRun.output` is sliced on write (historically ``[:20000]``), and
* it is an *update-in-place* column: several agents rewrite it after the call.

This table is append-only and its `raw_text` is an unbounded Text. It is
written BEFORE any semantic validation or recovery runs, so a rejection can
never destroy the thing it rejected.
"""
import uuid
from datetime import datetime, timezone

from sqlalchemy import DateTime, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

RAW_OUTPUT_STAGES = ["llm_raw", "recovery_input", "rejected_snapshot"]


def _uuid() -> str:
    return str(uuid.uuid4())


class ReviewRawOutput(Base):
    """Verbatim provider output for a review, kept independently of Review/AgentRun."""

    __tablename__ = "review_raw_outputs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    project_id: Mapped[str] = mapped_column(String(36), index=True, nullable=False)
    # Null when the run failed before/without producing a Review row.
    review_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    agent_run_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    # "llm_raw" = untouched provider text; the others record what recovery or
    # rejection was handed, so an auditor can replay the decision.
    stage: Mapped[str] = mapped_column(String(24), nullable=False, default="llm_raw",
                                       server_default="llm_raw")
    raw_text: Mapped[str] = mapped_column(Text, nullable=False)
    raw_sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    raw_chars: Mapped[int] = mapped_column(Integer, nullable=False, default=0,
                                           server_default="0")
    # Whether this text was later judged to have unresolved references; filled
    # in by a separate UPDATE of *this* copy — never by rewriting the original.
    semantic_status: Mapped[str | None] = mapped_column(String(32), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


def persist_raw_output(db, *, project_id: str, raw_text: str,
                       review_id: str | None = None,
                       agent_run_id: str | None = None,
                       stage: str = "llm_raw") -> ReviewRawOutput:
    """Append a verbatim copy. Never truncates, never overwrites."""
    import hashlib

    row = ReviewRawOutput(
        project_id=project_id,
        review_id=review_id,
        agent_run_id=agent_run_id,
        stage=stage,
        raw_text=raw_text,
        raw_sha256=hashlib.sha256(raw_text.encode("utf-8")).hexdigest(),
        raw_chars=len(raw_text),
        created_at=datetime.now(timezone.utc),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row
