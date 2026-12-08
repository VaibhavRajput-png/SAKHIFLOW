"""Initial SakhiFlow schema and immutable ledger triggers.

Revision ID: 20261208_0001
Revises:
Create Date: 2026-12-08
"""

from collections.abc import Sequence

from alembic import op

from app.db.models import Base

revision: str = "20261208_0001"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind)

    if bind.dialect.name == "postgresql":
        op.execute(
            """
            CREATE OR REPLACE FUNCTION reject_ledger_mutation()
            RETURNS TRIGGER AS $$
            BEGIN
                RAISE EXCEPTION 'ledger_entry is immutable; % is forbidden', TG_OP;
            END;
            $$ LANGUAGE plpgsql;
            """
        )
        op.execute(
            """
            CREATE TRIGGER ledger_entry_no_update_delete
                BEFORE UPDATE OR DELETE ON ledger_entry
                FOR EACH ROW
                EXECUTE FUNCTION reject_ledger_mutation();
            """
        )
        op.execute(
            """
            CREATE TRIGGER ledger_entry_no_truncate
                BEFORE TRUNCATE ON ledger_entry
                FOR EACH STATEMENT
                EXECUTE FUNCTION reject_ledger_mutation();
            """
        )
    elif bind.dialect.name == "sqlite":
        op.execute(
            """
            CREATE TRIGGER IF NOT EXISTS ledger_entry_no_update
                BEFORE UPDATE ON ledger_entry
                BEGIN
                    SELECT RAISE(ABORT, 'ledger_entry is immutable; UPDATE is forbidden');
                END;
            """
        )
        op.execute(
            """
            CREATE TRIGGER IF NOT EXISTS ledger_entry_no_delete
                BEFORE DELETE ON ledger_entry
                BEGIN
                    SELECT RAISE(ABORT, 'ledger_entry is immutable; DELETE is forbidden');
                END;
            """
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("DROP TRIGGER IF EXISTS ledger_entry_no_truncate ON ledger_entry;")
        op.execute("DROP TRIGGER IF EXISTS ledger_entry_no_update_delete ON ledger_entry;")
        op.execute("DROP FUNCTION IF EXISTS reject_ledger_mutation();")
    elif bind.dialect.name == "sqlite":
        op.execute("DROP TRIGGER IF EXISTS ledger_entry_no_update;")
        op.execute("DROP TRIGGER IF EXISTS ledger_entry_no_delete;")

    Base.metadata.drop_all(bind=bind)
