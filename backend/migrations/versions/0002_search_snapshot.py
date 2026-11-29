"""Preserve search criteria independently of subsequent request edits."""

import sqlalchemy as sa
from alembic import op

revision = "0002_search_snapshot"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "search_jobs",
        sa.Column("filters_snapshot", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
    )


def downgrade():
    op.drop_column("search_jobs", "filters_snapshot")
