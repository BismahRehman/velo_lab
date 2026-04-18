"""Convert backtest_type and strategy_type to enums1

Revision ID: 2f85f1aa5f29
Revises: 0b644f78f9d2
Create Date: 2025-10-30 18:08:22.257082
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '2f85f1aa5f29'
down_revision: Union[str, None] = '0b644f78f9d2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Create enum types only if they don't already exist
    op.execute("""
    DO $$
    BEGIN
        IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'backtesttype') THEN
            CREATE TYPE backtesttype AS ENUM ('FIXED', 'COMPOUNDED');
        END IF;
        IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'strategytype') THEN
            CREATE TYPE strategytype AS ENUM ('LONG', 'SHORT');
        END IF;
    END$$;
    """)

    # Alter the columns to use the new enum types
    op.alter_column(
        'backtest_snapshots',
        'backtest_type',
        type_=sa.Enum('FIXED', 'COMPOUNDED', name='backtesttype', native_enum=False),
        existing_type=sa.VARCHAR(),
        postgresql_using="backtest_type::backtesttype",
        nullable=False
    )

    op.alter_column(
        'backtest_snapshots',
        'strategy_type',
        type_=sa.Enum('LONG', 'SHORT', name='strategytype', native_enum=False),
        existing_type=sa.VARCHAR(),
        postgresql_using="strategy_type::strategytype",
        nullable=False
    )


def downgrade() -> None:
    # First, alter the columns back to VARCHAR
    op.alter_column(
        'backtest_snapshots',
        'strategy_type',
        type_=sa.VARCHAR(),
        existing_type=sa.Enum('LONG', 'SHORT', name='strategytype', native_enum=False),
        nullable=True
    )

    op.alter_column(
        'backtest_snapshots',
        'backtest_type',
        type_=sa.VARCHAR(),
        existing_type=sa.Enum('FIXED', 'COMPOUNDED', name='backtesttype', native_enum=False),
        nullable=True
    )

    # Drop enum types only if they exist
    op.execute("""
    DO $$
    BEGIN
        IF EXISTS (SELECT 1 FROM pg_type WHERE typname = 'strategytype') THEN
            DROP TYPE strategytype;
        END IF;
        IF EXISTS (SELECT 1 FROM pg_type WHERE typname = 'backtesttype') THEN
            DROP TYPE backtesttype;
        END IF;
    END$$;
    """)
