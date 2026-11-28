"""nature_features source_identifier and unique index

Adds the Natura site code (naturatunnus, e.g. FI0100005) as
source_identifier, so Natura areas can be upserted like the other nature
feature tables instead of only appended.

The column was missing from the baseline schema although the importer and
indicators.get_natura_overlap() both use it: a fresh database failed the
Natura import with "column source_identifier does not exist". IF NOT EXISTS
keeps this safe for databases where it had been added by hand.

feature_subtype is part of the key because one site can be both SAC and SPA
under the same site code, stored as two rows.

Existing rows keep source_identifier NULL until the Natura import is re-run
(it runs with replace=True, which deletes and rewrites them).

Revision ID: 328689de5434
Revises: 0604c543dc0e
Create Date: 2026-11-28

"""
from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "328689de5434"
down_revision: Union[str, Sequence[str], None] = "0604c543dc0e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("ALTER TABLE core.nature_features ADD COLUMN IF NOT EXISTS source_identifier TEXT")
    op.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS nature_features_source_identifier_idx
        ON core.nature_features (source_name, feature_subtype, source_identifier)
        """
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS core.nature_features_source_identifier_idx")
    op.execute("ALTER TABLE core.nature_features DROP COLUMN IF EXISTS source_identifier")
