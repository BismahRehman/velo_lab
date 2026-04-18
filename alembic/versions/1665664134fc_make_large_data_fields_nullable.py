"""make_large_data_fields_nullable

Revision ID: 1665664134fc
Revises: f6e113e1bdd6
Create Date: 2025-10-23 15:55:19.567102

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '1665664134fc'
down_revision: Union[str, None] = 'f6e113e1bdd6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Make large data fields nullable in recipes table
    op.alter_column('recipes', 'is_wf_pred_bt',
                   existing_type=sa.String(),
                   nullable=True)
    op.alter_column('recipes', 'os_wf_pred_bt',
                   existing_type=sa.String(),
                   nullable=True)
    
    # Make large data fields nullable in backtest_results table
    op.alter_column('backtest_results', 'equity_curve',
                   existing_type=sa.String(),
                   nullable=True)
    op.alter_column('backtest_results', 'return_scatter',
                   existing_type=sa.String(),
                   nullable=True)
    op.alter_column('backtest_results', 'binned_return',
                   existing_type=sa.String(),
                   nullable=True)


def downgrade() -> None:
    # Revert large data fields to NOT NULL in backtest_results table
    op.alter_column('backtest_results', 'binned_return',
                   existing_type=sa.String(),
                   nullable=False)
    op.alter_column('backtest_results', 'return_scatter',
                   existing_type=sa.String(),
                   nullable=False)
    op.alter_column('backtest_results', 'equity_curve',
                   existing_type=sa.String(),
                   nullable=False)
    
    # Revert large data fields to NOT NULL in recipes table
    op.alter_column('recipes', 'os_wf_pred_bt',
                   existing_type=sa.String(),
                   nullable=False)
    op.alter_column('recipes', 'is_wf_pred_bt',
                   existing_type=sa.String(),
                   nullable=False)
