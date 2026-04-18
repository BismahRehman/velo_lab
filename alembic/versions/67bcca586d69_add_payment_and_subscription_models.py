"""add_payment_and_subscription_models

Revision ID: 67bcca586d69
Revises: ca223a82ed02
Create Date: 2025-11-06 16:43:40.485784

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '67bcca586d69'
down_revision: Union[str, None] = 'ca223a82ed02'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Create enum types only if they don't exist (safe creation)
    op.execute("""
        DO $$ BEGIN
            CREATE TYPE subscriptionplan AS ENUM ('free', 'premium');
        EXCEPTION
            WHEN duplicate_object THEN null;
        END $$;
    """)
    op.execute("""
        DO $$ BEGIN
            CREATE TYPE subscriptionstatus AS ENUM ('active', 'inactive', 'cancelled', 'expired');
        EXCEPTION
            WHEN duplicate_object THEN null;
        END $$;
    """)
    op.execute("""
        DO $$ BEGIN
            CREATE TYPE paymentstatus AS ENUM ('pending', 'completed', 'failed', 'refunded', 'cancelled');
        EXCEPTION
            WHEN duplicate_object THEN null;
        END $$;
    """)
    op.execute("""
        DO $$ BEGIN
            CREATE TYPE transactiontype AS ENUM ('subscription_grant', 'manual_purchase', 'recipe_run', 'recipe_update', 'refund', 'admin_adjustment');
        EXCEPTION
            WHEN duplicate_object THEN null;
        END $$;
    """)

    # Create credit_balances table
    op.create_table('credit_balances',
    sa.Column('id', sa.String(), nullable=False),
    sa.Column('user_id', sa.String(), nullable=False),
    sa.Column('balance', sa.Integer(), nullable=False, server_default='0'),
    sa.Column('total_earned', sa.Integer(), nullable=False, server_default='0'),
    sa.Column('total_spent', sa.Integer(), nullable=False, server_default='0'),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('user_id')
    )
    op.create_index('idx_credit_balance_user_id', 'credit_balances', ['user_id'], unique=False)
    op.create_index(op.f('ix_credit_balances_user_id'), 'credit_balances', ['user_id'], unique=True)

    # Create user_subscriptions table
    op.create_table('user_subscriptions',
    sa.Column('id', sa.String(), nullable=False),
    sa.Column('user_id', sa.String(), nullable=False),
    sa.Column('plan_type', postgresql.ENUM('free', 'premium', name='subscriptionplan', create_type=False), nullable=False),
    sa.Column('status', postgresql.ENUM('active', 'inactive', 'cancelled', 'expired', name='subscriptionstatus', create_type=False), nullable=False),
    sa.Column('stripe_subscription_id', sa.String(), nullable=True),
    sa.Column('stripe_customer_id', sa.String(), nullable=True),
    sa.Column('stripe_price_id', sa.String(), nullable=True),
    sa.Column('started_at', sa.DateTime(), nullable=True),
    sa.Column('expires_at', sa.DateTime(), nullable=True),
    sa.Column('cancelled_at', sa.DateTime(), nullable=True),
    sa.Column('credits_granted', sa.Integer(), nullable=False, server_default='0'),
    sa.Column('is_free_plan_activated', sa.Boolean(), nullable=False, server_default='false'),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('idx_user_subscription_status', 'user_subscriptions', ['status'], unique=False)
    op.create_index('idx_user_subscription_stripe_sub', 'user_subscriptions', ['stripe_subscription_id'], unique=False)
    op.create_index('idx_user_subscription_user_id', 'user_subscriptions', ['user_id'], unique=False)
    op.create_index(op.f('ix_user_subscriptions_stripe_customer_id'), 'user_subscriptions', ['stripe_customer_id'], unique=False)
    op.create_index(op.f('ix_user_subscriptions_stripe_subscription_id'), 'user_subscriptions', ['stripe_subscription_id'], unique=True)
    op.create_index(op.f('ix_user_subscriptions_user_id'), 'user_subscriptions', ['user_id'], unique=False)

    # Create payment_transactions table (must be created before credit_transactions)
    op.create_table('payment_transactions',
    sa.Column('id', sa.String(), nullable=False),
    sa.Column('user_id', sa.String(), nullable=False),
    sa.Column('subscription_id', sa.String(), nullable=True),
    sa.Column('stripe_payment_intent_id', sa.String(), nullable=True),
    sa.Column('stripe_charge_id', sa.String(), nullable=True),
    sa.Column('stripe_customer_id', sa.String(), nullable=True),
    sa.Column('amount', sa.Numeric(precision=10, scale=2), nullable=False),
    sa.Column('currency', sa.String(), nullable=False, server_default='usd'),
    sa.Column('status', postgresql.ENUM('pending', 'completed', 'failed', 'refunded', 'cancelled', name='paymentstatus', create_type=False), nullable=False),
    sa.Column('payment_type', sa.String(), nullable=False),
    sa.Column('credits_purchased', sa.Integer(), nullable=True),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('extra_metadata', sa.JSON(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.Column('completed_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['subscription_id'], ['user_subscriptions.id'], ),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('idx_payment_transaction_created_at', 'payment_transactions', ['created_at'], unique=False)
    op.create_index('idx_payment_transaction_status', 'payment_transactions', ['status'], unique=False)
    op.create_index('idx_payment_transaction_stripe_pi', 'payment_transactions', ['stripe_payment_intent_id'], unique=False)
    op.create_index('idx_payment_transaction_user_id', 'payment_transactions', ['user_id'], unique=False)
    op.create_index(op.f('ix_payment_transactions_stripe_charge_id'), 'payment_transactions', ['stripe_charge_id'], unique=False)
    op.create_index(op.f('ix_payment_transactions_stripe_customer_id'), 'payment_transactions', ['stripe_customer_id'], unique=False)
    op.create_index(op.f('ix_payment_transactions_stripe_payment_intent_id'), 'payment_transactions', ['stripe_payment_intent_id'], unique=True)
    op.create_index(op.f('ix_payment_transactions_user_id'), 'payment_transactions', ['user_id'], unique=False)

    # Create credit_transactions table (after payment_transactions since it references it)
    op.create_table('credit_transactions',
    sa.Column('id', sa.String(), nullable=False),
    sa.Column('credit_balance_id', sa.String(), nullable=False),
    sa.Column('user_id', sa.String(), nullable=False),
    sa.Column('transaction_type', postgresql.ENUM('subscription_grant', 'manual_purchase', 'recipe_run', 'recipe_update', 'refund', 'admin_adjustment', name='transactiontype', create_type=False), nullable=False),
    sa.Column('amount', sa.Integer(), nullable=False),
    sa.Column('balance_before', sa.Integer(), nullable=False),
    sa.Column('balance_after', sa.Integer(), nullable=False),
    sa.Column('recipe_id', sa.String(), nullable=True),
    sa.Column('payment_id', sa.String(), nullable=True),
    sa.Column('subscription_id', sa.String(), nullable=True),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('extra_metadata', sa.JSON(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['credit_balance_id'], ['credit_balances.id'], ),
    sa.ForeignKeyConstraint(['payment_id'], ['payment_transactions.id'], ),
    sa.ForeignKeyConstraint(['recipe_id'], ['recipes.id'], ),
    sa.ForeignKeyConstraint(['subscription_id'], ['user_subscriptions.id'], ),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('idx_credit_transaction_created_at', 'credit_transactions', ['created_at'], unique=False)
    op.create_index('idx_credit_transaction_recipe_id', 'credit_transactions', ['recipe_id'], unique=False)
    op.create_index('idx_credit_transaction_type', 'credit_transactions', ['transaction_type'], unique=False)
    op.create_index('idx_credit_transaction_user_id', 'credit_transactions', ['user_id'], unique=False)
    op.create_index(op.f('ix_credit_transactions_created_at'), 'credit_transactions', ['created_at'], unique=False)
    op.create_index(op.f('ix_credit_transactions_credit_balance_id'), 'credit_transactions', ['credit_balance_id'], unique=False)
    op.create_index(op.f('ix_credit_transactions_user_id'), 'credit_transactions', ['user_id'], unique=False)


def downgrade() -> None:
    # Drop tables in reverse order
    op.drop_index(op.f('ix_credit_transactions_user_id'), table_name='credit_transactions')
    op.drop_index(op.f('ix_credit_transactions_credit_balance_id'), table_name='credit_transactions')
    op.drop_index(op.f('ix_credit_transactions_created_at'), table_name='credit_transactions')
    op.drop_index('idx_credit_transaction_user_id', table_name='credit_transactions')
    op.drop_index('idx_credit_transaction_type', table_name='credit_transactions')
    op.drop_index('idx_credit_transaction_recipe_id', table_name='credit_transactions')
    op.drop_index('idx_credit_transaction_created_at', table_name='credit_transactions')
    op.drop_table('credit_transactions')
    op.drop_index(op.f('ix_payment_transactions_user_id'), table_name='payment_transactions')
    op.drop_index(op.f('ix_payment_transactions_stripe_payment_intent_id'), table_name='payment_transactions')
    op.drop_index(op.f('ix_payment_transactions_stripe_customer_id'), table_name='payment_transactions')
    op.drop_index(op.f('ix_payment_transactions_stripe_charge_id'), table_name='payment_transactions')
    op.drop_index('idx_payment_transaction_user_id', table_name='payment_transactions')
    op.drop_index('idx_payment_transaction_stripe_pi', table_name='payment_transactions')
    op.drop_index('idx_payment_transaction_status', table_name='payment_transactions')
    op.drop_index('idx_payment_transaction_created_at', table_name='payment_transactions')
    op.drop_table('payment_transactions')
    op.drop_index(op.f('ix_user_subscriptions_user_id'), table_name='user_subscriptions')
    op.drop_index(op.f('ix_user_subscriptions_stripe_subscription_id'), table_name='user_subscriptions')
    op.drop_index(op.f('ix_user_subscriptions_stripe_customer_id'), table_name='user_subscriptions')
    op.drop_index('idx_user_subscription_user_id', table_name='user_subscriptions')
    op.drop_index('idx_user_subscription_stripe_sub', table_name='user_subscriptions')
    op.drop_index('idx_user_subscription_status', table_name='user_subscriptions')
    op.drop_table('user_subscriptions')
    op.drop_index(op.f('ix_credit_balances_user_id'), table_name='credit_balances')
    op.drop_index('idx_credit_balance_user_id', table_name='credit_balances')
    op.drop_table('credit_balances')

    # Drop enum types
    op.execute("DROP TYPE IF EXISTS transactiontype")
    op.execute("DROP TYPE IF EXISTS paymentstatus")
    op.execute("DROP TYPE IF EXISTS subscriptionstatus")
    op.execute("DROP TYPE IF EXISTS subscriptionplan")
