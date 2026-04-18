"""add_comprehensive_logging_tables

Revision ID: 0618c3a8485e
Revises: 9d7134552079
Create Date: 2025-09-24 16:39:52.520084
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "0618c3a8485e"
down_revision: Union[str, None] = "9d7134552079"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Reuse enums if they already exist to prevent DuplicateObjectError
    loglevel_enum = sa.Enum(
        "DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL",
        name="loglevel", create_type=False
    )
    activitytype_enum = sa.Enum(
        "LOGIN", "LOGOUT", "RECIPE_CREATE", "RECIPE_UPDATE",
        "RECIPE_DELETE", "RECIPE_EXECUTE", "RECIPE_BACKTEST",
        "RECIPE_EXPORT", "RECIPE_DUPLICATE", "USER_CREATE",
        "USER_UPDATE", "PASSWORD_RESET", "API_ACCESS", "ERROR",
        name="activitytype", create_type=False
    )

    # system_logs table
    op.create_table(
        "system_logs",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("log_level", loglevel_enum, nullable=False),
        sa.Column("component", sa.String(), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("details", sa.JSON(), nullable=True),
        sa.Column("metrics", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("idx_system_log_component", "system_logs", ["component"], unique=False)
    op.create_index("idx_system_log_created_at", "system_logs", ["created_at"], unique=False)
    op.create_index("idx_system_log_level", "system_logs", ["log_level"], unique=False)

    # blacklisted_tokens table
    op.create_table(
        "blacklisted_tokens",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("token", sa.String(), nullable=False),
        sa.Column("token_type", sa.String(), nullable=False),
        sa.Column("blacklisted_at", sa.DateTime(), nullable=True),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("user_id", sa.String(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_blacklisted_tokens_token"), "blacklisted_tokens", ["token"], unique=True)

    # user_activity_logs table
    op.create_table(
        "user_activity_logs",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("user_id", sa.String(), nullable=True),
        sa.Column("activity_type", activitytype_enum, nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("ip_address", sa.String(), nullable=True),
        sa.Column("user_agent", sa.Text(), nullable=True),
        sa.Column("request_id", sa.String(), nullable=True),
        sa.Column("endpoint", sa.String(), nullable=True),
        sa.Column("method", sa.String(), nullable=True),
        sa.Column("status_code", sa.Integer(), nullable=True),
        sa.Column("execution_time", sa.Float(), nullable=True),
        sa.Column("log_metadata", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("idx_user_activity_created_at", "user_activity_logs", ["created_at"], unique=False)
    op.create_index("idx_user_activity_request_id", "user_activity_logs", ["request_id"], unique=False)
    op.create_index("idx_user_activity_type", "user_activity_logs", ["activity_type"], unique=False)
    op.create_index("idx_user_activity_user_id", "user_activity_logs", ["user_id"], unique=False)

    # recipe_execution_logs table
    op.create_table(
        "recipe_execution_logs",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("recipe_id", sa.String(), nullable=False),
        sa.Column("user_id", sa.String(), nullable=False),
        sa.Column("execution_type", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("started_at", sa.DateTime(), nullable=False),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.Column("total_runtime", sa.Float(), nullable=True),
        sa.Column("input_parameters", sa.JSON(), nullable=True),
        sa.Column("output_summary", sa.JSON(), nullable=True),
        sa.Column("error_details", sa.JSON(), nullable=True),
        sa.Column("resource_usage", sa.JSON(), nullable=True),
        sa.Column("request_id", sa.String(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["recipe_id"], ["recipes.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("idx_recipe_exec_recipe_id", "recipe_execution_logs", ["recipe_id"], unique=False)
    op.create_index("idx_recipe_exec_started_at", "recipe_execution_logs", ["started_at"], unique=False)
    op.create_index("idx_recipe_exec_status", "recipe_execution_logs", ["status"], unique=False)
    op.create_index("idx_recipe_exec_type", "recipe_execution_logs", ["execution_type"], unique=False)
    op.create_index("idx_recipe_exec_user_id", "recipe_execution_logs", ["user_id"], unique=False)

    # error_logs table
    op.create_table(
        "error_logs",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("user_id", sa.String(), nullable=True),
        sa.Column("recipe_id", sa.String(), nullable=True),
        sa.Column("execution_log_id", sa.String(), nullable=True),
        sa.Column("error_code", sa.String(), nullable=False),
        sa.Column("error_type", sa.String(), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=False),
        sa.Column("stack_trace", sa.Text(), nullable=True),
        sa.Column("severity", loglevel_enum, nullable=False),
        sa.Column("context", sa.JSON(), nullable=True),
        sa.Column("request_id", sa.String(), nullable=True),
        sa.Column("endpoint", sa.String(), nullable=True),
        sa.Column("method", sa.String(), nullable=True),
        sa.Column("ip_address", sa.String(), nullable=True),
        sa.Column("user_agent", sa.Text(), nullable=True),
        sa.Column("resolved", sa.Boolean(), nullable=False),
        sa.Column("resolved_at", sa.DateTime(), nullable=True),
        sa.Column("resolved_by", sa.String(), nullable=True),
        sa.Column("resolution_notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["execution_log_id"], ["recipe_execution_logs.id"]),
        sa.ForeignKeyConstraint(["recipe_id"], ["recipes.id"]),
        sa.ForeignKeyConstraint(["resolved_by"], ["users.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("idx_error_log_created_at", "error_logs", ["created_at"], unique=False)
    op.create_index("idx_error_log_error_code", "error_logs", ["error_code"], unique=False)
    op.create_index("idx_error_log_recipe_id", "error_logs", ["recipe_id"], unique=False)
    op.create_index("idx_error_log_request_id", "error_logs", ["request_id"], unique=False)
    op.create_index("idx_error_log_resolved", "error_logs", ["resolved"], unique=False)
    op.create_index("idx_error_log_severity", "error_logs", ["severity"], unique=False)
    op.create_index("idx_error_log_user_id", "error_logs", ["user_id"], unique=False)


def downgrade() -> None:
    # Drop error_logs
    op.drop_index("idx_error_log_user_id", table_name="error_logs")
    op.drop_index("idx_error_log_severity", table_name="error_logs")
    op.drop_index("idx_error_log_resolved", table_name="error_logs")
    op.drop_index("idx_error_log_request_id", table_name="error_logs")
    op.drop_index("idx_error_log_recipe_id", table_name="error_logs")
    op.drop_index("idx_error_log_error_code", table_name="error_logs")
    op.drop_index("idx_error_log_created_at", table_name="error_logs")
    op.drop_table("error_logs")

    # Drop recipe_execution_logs
    op.drop_index("idx_recipe_exec_user_id", table_name="recipe_execution_logs")
    op.drop_index("idx_recipe_exec_type", table_name="recipe_execution_logs")
    op.drop_index("idx_recipe_exec_status", table_name="recipe_execution_logs")
    op.drop_index("idx_recipe_exec_started_at", table_name="recipe_execution_logs")
    op.drop_index("idx_recipe_exec_recipe_id", table_name="recipe_execution_logs")
    op.drop_table("recipe_execution_logs")

    # Drop user_activity_logs
    op.drop_index("idx_user_activity_user_id", table_name="user_activity_logs")
    op.drop_index("idx_user_activity_type", table_name="user_activity_logs")
    op.drop_index("idx_user_activity_request_id", table_name="user_activity_logs")
    op.drop_index("idx_user_activity_created_at", table_name="user_activity_logs")
    op.drop_table("user_activity_logs")

    # Drop blacklisted_tokens
    op.drop_index(op.f("ix_blacklisted_tokens_token"), table_name="blacklisted_tokens")
    op.drop_table("blacklisted_tokens")

    # Drop system_logs
    op.drop_index("idx_system_log_level", table_name="system_logs")
    op.drop_index("idx_system_log_created_at", table_name="system_logs")
    op.drop_index("idx_system_log_component", table_name="system_logs")
    op.drop_table("system_logs")

    # Safely drop enums if they exist (optional)
    sa.Enum(name="loglevel").drop(op.get_bind(), checkfirst=True)
    sa.Enum(name="activitytype").drop(op.get_bind(), checkfirst=True)
