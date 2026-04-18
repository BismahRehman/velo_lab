"""add_validation_type_to_time_config_snapshots

Revision ID: 8ba1c1c60991
Revises: 552812c77c26
Create Date: 2025-10-29 17:00:18.259901

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '8ba1c1c60991'
down_revision: Union[str, None] = '552812c77c26'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Add validation_type column to time_config_snapshots table
    # For existing snapshots without validation_type, set default to 'walkforward'
    op.add_column('time_config_snapshots', 
                  sa.Column('validation_type', sa.String(), nullable=True))
    
    # Update existing rows with a default value
    op.execute("""
        UPDATE time_config_snapshots 
        SET validation_type = 'walkforward' 
        WHERE validation_type IS NULL
    """)
    
    # Now make the column NOT NULL (since new snapshots will always have this field)
    # Note: This might fail if there are still NULL values, but we just set defaults above
    op.alter_column('time_config_snapshots', 'validation_type', nullable=False)


def downgrade() -> None:
    # Remove validation_type column
    op.drop_column('time_config_snapshots', 'validation_type')
