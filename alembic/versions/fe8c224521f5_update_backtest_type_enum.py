"""update_backtest_type_enum

Revision ID: fe8c224521f5
Revises: 7bc2c29ee722
Create Date: 2025-03-03 15:04:45.412732

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'fe8c224521f5'
down_revision: Union[str, None] = '7bc2c29ee722'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade():
    # Create a new enum type
    op.execute("CREATE TYPE backtesttype_new AS ENUM ('FIXED', 'COMPOUNDED')")
    
    # Update the column to use the new type
    op.execute("""
        ALTER TABLE backtest_results 
        ALTER COLUMN backtest_type TYPE backtesttype_new 
        USING backtest_type::text::backtesttype_new
    """)
    
    # Drop the old type
    op.execute("DROP TYPE backtesttype")
    
    # Rename the new type to the old name
    op.execute("ALTER TYPE backtesttype_new RENAME TO backtesttype")

def downgrade():
    # Create the old enum type
    op.execute("CREATE TYPE backtesttype_new AS ENUM ('FIXED', 'COMPOUND')")
    
    # Update the column to use the old type
    op.execute("""
        ALTER TABLE backtest_results 
        ALTER COLUMN backtest_type TYPE backtesttype_new 
        USING backtest_type::text::backtesttype_new
    """)
    
    # Drop the new type
    op.execute("DROP TYPE backtesttype")
    
    # Rename back to the original name
    op.execute("ALTER TYPE backtesttype_new RENAME TO backtesttype")