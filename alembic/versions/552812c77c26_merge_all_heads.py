"""merge_all_heads

Revision ID: 552812c77c26
Revises: cc42f0f5f323, 1665664134fc
Create Date: 2025-10-28 14:00:54.474719

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '552812c77c26'
down_revision: Union[str, None] = ('cc42f0f5f323', '1665664134fc')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
