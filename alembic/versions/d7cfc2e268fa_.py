"""Added is_community_recipe in RecipeShare table

Revision ID: d7cfc2e268fa
Revises: 6c22a0e90690
Create Date: 2025-11-12 17:08:34.263288
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd7cfc2e268fa'
down_revision: Union[str, None] = '6c22a0e90690'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Add column 'is_community_recipe'
    op.add_column('recipe_shares', sa.Column('is_community_recipe', sa.Boolean(), nullable=True))


def downgrade() -> None:
    # Remove column 'is_community_recipe'
    op.drop_column('recipe_shares', 'is_community_recipe')
