"""update recipe history for new large data fields

Revision ID: 7656c953cc23
Revises: b2979c08925d
Create Date: 2025-10-01 19:43:26.375406

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '7656c953cc23'
down_revision: Union[str, None] = 'b2979c08925d'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Large data tables removed - using S3 storage instead
    # No need to add columns to non-existent tables
    
    # Create indexes safely (skip if already exist)
    bind = op.get_bind()

    existing_recipe_indexes = [
        row[0] for row in bind.execute(
            sa.text("SELECT indexname FROM pg_indexes WHERE tablename = 'recipe_history'")
        ).fetchall()
    ]

    if 'ix_recipe_history_recipe_id' not in existing_recipe_indexes:
        op.create_index('ix_recipe_history_recipe_id', 'recipe_history', ['recipe_id'])
    if 'ix_recipe_history_version_number' not in existing_recipe_indexes:
        op.create_index('ix_recipe_history_version_number', 'recipe_history', ['recipe_id', 'version_number'])
    if 'ix_recipe_history_created_at' not in existing_recipe_indexes:
        op.create_index('ix_recipe_history_created_at', 'recipe_history', ['created_at'])


def downgrade() -> None:
    # Drop indexes (large data tables removed - using S3 storage instead)
    op.drop_index('ix_recipe_history_created_at', table_name='recipe_history')
    op.drop_index('ix_recipe_history_version_number', table_name='recipe_history')
    op.drop_index('ix_recipe_history_recipe_id', table_name='recipe_history')
