"""Add TRIAL role to UserRole enum

Revision ID: c42e78500758
Revises: 75c95b33b7a8
Create Date: 2025-11-25 19:56:43.904860

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c42e78500758'
down_revision: Union[str, None] = '75c95b33b7a8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade():
    # Create the enum type if it doesn't exist
    op.execute("""
    DO $$
    BEGIN
        IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'userrole') THEN
            CREATE TYPE userrole AS ENUM ('admin', 'premium', 'non_subscribed', 'trial');
        ELSE
            -- Add the 'trial' value if it doesn't exist
            IF NOT EXISTS (
                SELECT 1 FROM pg_enum 
                WHERE enumtypid = 'userrole'::regtype 
                AND enumlabel = 'trial'
            ) THEN
                ALTER TYPE userrole ADD VALUE 'trial';
            END IF;
        END IF;
    END
    $$;
    """)
    
    # Add trial_ends_at column
    op.add_column('users', 
        sa.Column('trial_ends_at', sa.DateTime(), nullable=True)
    )

def downgrade():
    # Drop the column first
    op.drop_column('users', 'trial_ends_at')
    
    # Note: We can't remove the enum value in PostgreSQL, but we can rename the type
    # and create a new one without the 'trial' value
    op.execute("""
    ALTER TYPE userrole RENAME TO userrole_old;
    CREATE TYPE userrole AS ENUM('admin', 'premium', 'non_subscribed');
    ALTER TABLE users 
        ALTER COLUMN role TYPE userrole 
        USING (CASE 
            WHEN role::text = 'trial' THEN 'non_subscribed'::userrole 
            ELSE role::text::userrole 
        END);
    DROP TYPE userrole_old;
    """)