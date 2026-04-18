"""convert_large_data_fields_to_s3_keys

Revision ID: f6e113e1bdd6
Revises: 7656c953cc23
Create Date: 2025-10-22 20:46:08.310599

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'f6e113e1bdd6'
down_revision: Union[str, None] = '7656c953cc23'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Update recipes table - convert JSON fields to String for S3 keys
    op.alter_column('recipes', 'is_wf_pred_bt', 
                   existing_type=postgresql.JSON(astext_type=sa.Text()),
                   type_=sa.String(),
                   existing_nullable=True)
    op.alter_column('recipes', 'os_wf_pred_bt', 
                   existing_type=postgresql.JSON(astext_type=sa.Text()),
                   type_=sa.String(),
                   existing_nullable=True)
    
    # Update backtest_results table - convert JSON fields to String for S3 keys
    op.alter_column('backtest_results', 'equity_curve', 
                   existing_type=postgresql.JSON(astext_type=sa.Text()),
                   type_=sa.String(),
                   existing_nullable=True)
    op.alter_column('backtest_results', 'return_scatter', 
                   existing_type=postgresql.JSON(astext_type=sa.Text()),
                   type_=sa.String(),
                   existing_nullable=True)
    op.alter_column('backtest_results', 'binned_return', 
                   existing_type=postgresql.JSON(astext_type=sa.Text()),
                   type_=sa.String(),
                   existing_nullable=True)
    
    # Add S3 key fields to recipe_snapshots table
    op.add_column('recipe_snapshots', sa.Column('is_wf_pred_bt', sa.String(), nullable=True))
    op.add_column('recipe_snapshots', sa.Column('os_wf_pred_bt', sa.String(), nullable=True))
    
    # Add S3 key fields to backtest_snapshots table
    # equity_curve is new, return_scatter and binned_return already exist as JSON
    op.add_column('backtest_snapshots', sa.Column('equity_curve', sa.String(), nullable=True))
    
    # Convert existing JSON columns to String for S3 keys
    op.alter_column('backtest_snapshots', 'return_scatter', 
                   existing_type=postgresql.JSON(astext_type=sa.Text()),
                   type_=sa.String(),
                   existing_nullable=True)
    op.alter_column('backtest_snapshots', 'binned_return', 
                   existing_type=postgresql.JSON(astext_type=sa.Text()),
                   type_=sa.String(),
                   existing_nullable=True)


def downgrade() -> None:
    # Revert backtest_snapshots table changes
    op.drop_column('backtest_snapshots', 'equity_curve')
    
    # Revert existing columns back to JSON
    op.alter_column('backtest_snapshots', 'return_scatter', 
                   existing_type=sa.String(),
                   type_=postgresql.JSON(astext_type=sa.Text()),
                   existing_nullable=True)
    op.alter_column('backtest_snapshots', 'binned_return', 
                   existing_type=sa.String(),
                   type_=postgresql.JSON(astext_type=sa.Text()),
                   existing_nullable=True)
    
    # Remove S3 key fields from recipe_snapshots table
    op.drop_column('recipe_snapshots', 'os_wf_pred_bt')
    op.drop_column('recipe_snapshots', 'is_wf_pred_bt')
    
    # Revert backtest_results table changes
    op.alter_column('backtest_results', 'binned_return', 
                   existing_type=sa.String(),
                   type_=postgresql.JSON(astext_type=sa.Text()),
                   existing_nullable=True)
    op.alter_column('backtest_results', 'return_scatter', 
                   existing_type=sa.String(),
                   type_=postgresql.JSON(astext_type=sa.Text()),
                   existing_nullable=True)
    op.alter_column('backtest_results', 'equity_curve', 
                   existing_type=sa.String(),
                   type_=postgresql.JSON(astext_type=sa.Text()),
                   existing_nullable=True)
    
    # Revert recipes table changes
    op.alter_column('recipes', 'os_wf_pred_bt', 
                   existing_type=sa.String(),
                   type_=postgresql.JSON(astext_type=sa.Text()),
                   existing_nullable=True)
    op.alter_column('recipes', 'is_wf_pred_bt', 
                   existing_type=sa.String(),
                   type_=postgresql.JSON(astext_type=sa.Text()),
                   existing_nullable=True)