"""Sprint 30 阶段 1.4: enforce business-key uniqueness (requirements.code,
adrs.code, documents version) and repair the historical damage caused by
batch numbering.

Root cause (confirmed against live data, not inferred):
`func.max(code)` cannot see rows already added to an unflushed Session, so any
loop that called a `_next_code(db, ...)` helper per row assigned the SAME code
to every row in the batch. Live data carried the damage:
  - one project held 11 requirements all numbered RQ-010 (11 distinct titles,
    identical created_at to the microsecond -> single batch, not a race)
  - the same project held 7 ADRs all numbered ADR-001
`requirement_agent._persist_llm` had already been fixed; `adrs.generate_adrs`
was still broken and is fixed in this same change.

Note on documents: the constraint is (project_id, doc_type, VERSION), *not*
(project_id, doc_type). Multiple rows per (project, doc_type) are intentional —
Sprint 20-D1 bumps `version` on regeneration, and live data legitimately holds
implementation_plan at v1.4 and v1.5 with different content. Constraining on
(project_id, doc_type) would break document versioning outright.

Data repair strategy: minimal churn. Within each duplicate group the earliest
row (created_at, then id) KEEPS its existing code/version; the extras are
assigned fresh values continuing after the group's current maximum. Rows that
were never duplicated are left completely untouched, so codes already quoted in
generated documents stay valid wherever possible.

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
"""
from __future__ import annotations

from alembic import context, op
import sqlalchemy as sa

revision = "e5f6a7b8c9d0"
down_revision = "d4e5f6a7b8c9"
branch_labels = None
depends_on = None


UQ_REQUIREMENTS = "uq_requirements_project_code"
UQ_ADRS = "uq_adrs_project_code"
UQ_DOCUMENTS = "uq_documents_project_type_version"


def _renumber_codes(conn, table: str, prefix: str) -> int:
    """Give every duplicate `(project_id, code)` row a unique code.

    Returns the number of rows updated. The earliest row in each group keeps its
    code; later rows continue after the project's current highest number.
    """
    dupes = conn.execute(
        sa.text(
            f"""
            SELECT project_id, code
            FROM {table}
            GROUP BY project_id, code
            HAVING COUNT(*) > 1
            """
        )
    ).fetchall()
    updated = 0
    for project_id, code in dupes:
        # Highest number currently used anywhere in this project.
        rows = conn.execute(
            sa.text(f"SELECT code FROM {table} WHERE project_id = :p"),
            {"p": project_id},
        ).fetchall()
        highest = 0
        for (existing,) in rows:
            try:
                highest = max(highest, int(str(existing).split("-")[1]))
            except (IndexError, ValueError):
                continue

        # All rows sharing this code, oldest first; the first one keeps `code`.
        group = conn.execute(
            sa.text(
                f"""
                SELECT id FROM {table}
                WHERE project_id = :p AND code = :c
                ORDER BY created_at, id
                """
            ),
            {"p": project_id, "c": code},
        ).fetchall()
        for (row_id,) in group[1:]:
            highest += 1
            conn.execute(
                sa.text(f"UPDATE {table} SET code = :new WHERE id = :i"),
                {"new": f"{prefix}-{highest:03d}", "i": row_id},
            )
            updated += 1
    return updated


def _renumber_document_versions(conn) -> int:
    """Give every duplicate `(project_id, doc_type, version)` row a unique version.

    The earliest row keeps its version; later rows step up by 0.1 from the
    highest version currently present for that (project_id, doc_type).
    """
    dupes = conn.execute(
        sa.text(
            """
            SELECT project_id, doc_type, version
            FROM documents
            GROUP BY project_id, doc_type, version
            HAVING COUNT(*) > 1
            """
        )
    ).fetchall()
    updated = 0
    for project_id, doc_type, version in dupes:
        rows = conn.execute(
            sa.text(
                """
                SELECT version FROM documents
                WHERE project_id = :p AND doc_type = :t
                """
            ),
            {"p": project_id, "t": doc_type},
        ).fetchall()
        highest = 0.0
        for (existing,) in rows:
            try:
                highest = max(highest, float(existing))
            except (TypeError, ValueError):
                continue

        group = conn.execute(
            sa.text(
                """
                SELECT id FROM documents
                WHERE project_id = :p AND doc_type = :t AND version = :v
                ORDER BY created_at, id
                """
            ),
            {"p": project_id, "t": doc_type, "v": version},
        ).fetchall()
        for (row_id,) in group[1:]:
            highest = round(highest + 0.1, 1)
            conn.execute(
                sa.text("UPDATE documents SET version = :new WHERE id = :i"),
                {"new": f"{highest:g}", "i": row_id},
            )
            updated += 1
    return updated


def upgrade() -> None:
    # The data repair reads existing rows to decide the new codes, so `--sql`
    # (offline) mode cannot express it. Fail with a clear reason rather than an
    # AttributeError on a None connection.
    if context.is_offline_mode():
        raise RuntimeError(
            "e5f6a7b8c9d0 repairs duplicate business keys by inspecting live rows "
            "and cannot run in --sql/offline mode. Run it against the database."
        )

    conn = op.get_bind()

    reqs = _renumber_codes(conn, "requirements", "RQ")
    adrs = _renumber_codes(conn, "adrs", "ADR")
    docs = _renumber_document_versions(conn)
    print(
        f"[migration e5f6a7b8c9d0] renumbered requirements={reqs}, "
        f"adrs={adrs}, document versions={docs}"
    )

    op.create_unique_constraint(UQ_REQUIREMENTS, "requirements", ["project_id", "code"])
    op.create_unique_constraint(UQ_ADRS, "adrs", ["project_id", "code"])
    op.create_unique_constraint(
        UQ_DOCUMENTS, "documents", ["project_id", "doc_type", "version"]
    )


def downgrade() -> None:
    # Only the constraints come off. The renumbering is NOT reverted: the old
    # state was corrupt (duplicate business keys) and the original codes are not
    # recoverable from the rows themselves.
    op.drop_constraint(UQ_DOCUMENTS, "documents", type_="unique")
    op.drop_constraint(UQ_ADRS, "adrs", type_="unique")
    op.drop_constraint(UQ_REQUIREMENTS, "requirements", type_="unique")
