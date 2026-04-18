"""add_history_id_to_recipe_shares

Revision ID: ca223a82ed02
Revises: 2f85f1aa5f29
Create Date: 2025-10-31 18:41:16.381507

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'ca223a82ed02'
down_revision: Union[str, None] = '2f85f1aa5f29'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Add history_id column to recipe_shares table
    op.add_column('recipe_shares', sa.Column('history_id', sa.String(), nullable=True))
    
    # Add foreign key constraint
    op.create_foreign_key(
        'fk_recipe_shares_history_id_recipe_history',
        'recipe_shares', 
        'recipe_history',
        ['history_id'], 
        ['id']
    )


def downgrade() -> None:
    # Drop foreign key constraint
    op.drop_constraint('fk_recipe_shares_history_id_recipe_history', 'recipe_shares', type_='foreignkey')
    
    # Drop history_id column
    op.drop_column('recipe_shares', 'history_id')
