"""add_recipe_view_activity_type

Revision ID: 1cac267201dd
Revises: 750120a2a6b5
Create Date: 2025-09-25 15:54:42.284043

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '1cac267201dd'
down_revision: Union[str, None] = '750120a2a6b5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Add the new RECIPE_VIEW value to the activitytype enum
    op.execute("ALTER TYPE activitytype ADD VALUE 'RECIPE_VIEW'")


def downgrade() -> None:
    # Note: PostgreSQL doesn't support removing enum values directly
    # This would require recreating the enum type, which is complex
    # For now, we'll leave the enum value in place
    pass
