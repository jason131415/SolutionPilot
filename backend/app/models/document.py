from datetime import datetime
from uuid import uuid4

from sqlalchemy import DateTime, ForeignKey, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

DOCUMENT_TYPES = [
    "requirement_analysis",
    "clarification_list",
    "solution_proposal",
    "technical_proposal",
    "poc_proposal",
    "implementation_plan",
    "risk_register",
    "executive_summary",
]

DOCUMENT_TYPE_LABELS = {
    "requirement_analysis": "Requirement Analysis",
    "clarification_list": "Clarification List",
    "solution_proposal": "Solution Proposal",
    "technical_proposal": "Technical Proposal",
    "poc_proposal": "PoC Proposal",
    "implementation_plan": "Implementation Plan",
    "risk_register": "Risk Register",
    "executive_summary": "Executive Summary",
}


def _uuid() -> str:
    return str(uuid4())


class Document(Base):
    """Generated Markdown document (spec §11.3). MVP generates Markdown only."""

    __tablename__ = "documents"

    # Sprint 30 阶段 1.4: uniqueness is on (project_id, doc_type, VERSION), not
    # (project_id, doc_type). Multiple rows per (project, doc_type) are the
    # intended design — Sprint 20-D1 bumps `version` on every regeneration, and
    # live data legitimately holds implementation_plan at both v1.4 and v1.5.
    # What must not happen is two rows claiming the SAME version, which is what
    # concurrent regenerations produce (both read the same latest version, both
    # write latest+0.1).
    __table_args__ = (
        UniqueConstraint(
            "project_id",
            "doc_type",
            "version",
            name="uq_documents_project_type_version",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    doc_type: Mapped[str] = mapped_column(String(40), index=True)
    title: Mapped[str] = mapped_column(String(200))
    content: Mapped[str] = mapped_column(Text)
    source_type: Mapped[str] = mapped_column(
        String(20), nullable=False, default="template", server_default="template"
    )
    # D04: deterministic fact-verification metadata. source_hash fingerprints the
    # structured facts that generated this document; when it no longer matches the
    # project's current facts the document is stale. verification_status is
    # "verified" when the minimal checks passed, "needs_review" otherwise.
    source_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    verification_status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="pending", server_default="pending"
    )
    missing_facts: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    # B2-R4 / F-P1-2 + I-1: why this document is not the LLM's own output.
    # A template downgrade is legitimate; it is only a defect when invisible —
    # Run 04's requirement_analysis fell back to a 196,520-char template purely
    # because the call budget ran out, and nothing recorded that.
    # {
    #   "source": "llm" | "template",
    #   "reason": str,                 # e.g. "LLM call budget exhausted (3 calls)"
    #   "llm_conflicts": list,         # structured-fact conflicts, if any
    #   "agent_run_id": str | None,
    #   "degraded_at": str
    # }
    generation_audit: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    # Sprint 20-D1: deliverable versioning — "1.0" on first generation, bumped
    # by 0.1 every regeneration of the same doc_type.
    version: Mapped[str] = mapped_column(
        String(12), nullable=False, default="1.0", server_default="1.0"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
