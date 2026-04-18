"""add_recipe_view_activity_type_uppercase

Revision ID: b0470a1939d9
Revises: 1cac267201dd
Create Date: 2025-09-25 15:58:23.685500

"""
from typing import Sequence, Union
from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'b0470a1939d9'
down_revision: Union[str, None] = '1cac267201dd'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Add RECIPE_VIEW only if it does not already exist
    op.execute("""
    DO $$
    BEGIN
        IF NOT EXISTS (
            SELECT 1 FROM pg_enum
            WHERE enumlabel = 'RECIPE_VIEW'
              AND enumtypid = (SELECT oid FROM pg_type WHERE typname = 'activitytype')
        ) THEN
            ALTER TYPE activitytype ADD VALUE 'RECIPE_VIEW';
        END IF;
    END$$;
    """)


def downgrade() -> None:
    # Note: PostgreSQL doesn't support removing enum values directly
    # This would require recreating the enum type, which is complex
    # For now, we'll leave the enum value in place
    pass
