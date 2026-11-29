"""Distinguish legacy filter fallback from intentionally empty frozen criteria.

Old workers treated every empty object as absent. Mark those existing records
with JSON null; new jobs persist an authoritative object, including {}. JSON
null is a value inside the existing non-null JSON column, not a SQL NULL.
"""

import sqlalchemy as sa
from alembic import op

revision = "0003_legacy_search_snapshot"
down_revision = "0002_search_snapshot"
branch_labels = None
depends_on = None


SEARCH_JOBS = sa.table("search_jobs", sa.column("filters_snapshot", sa.JSON()))


def upgrade() -> None:
    op.execute(
        SEARCH_JOBS.update()
        .where(sa.cast(SEARCH_JOBS.c.filters_snapshot, sa.String()) == "{}")
        .values(filters_snapshot=sa.literal_column("'null'"))
    )


def downgrade() -> None:
    op.execute(
        SEARCH_JOBS.update()
        .where(sa.cast(SEARCH_JOBS.c.filters_snapshot, sa.String()) == "null")
        .values(filters_snapshot=sa.literal_column("'{}'"))
    )
