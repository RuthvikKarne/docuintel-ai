"""Bootstrap DocuIntel's current schema, including audit and verification tables."""
from alembic import op
from app.db import Base
import app.models  # noqa: F401

revision = "20261214_0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # create_all is idempotent and lets this baseline initialize both new databases
    # and pre-Alembic MVP databases without dropping existing rows.
    Base.metadata.create_all(bind=op.get_bind(), checkfirst=True)


def downgrade() -> None:
    raise RuntimeError("The initial baseline is irreversible; back up the database before any schema rollback.")
