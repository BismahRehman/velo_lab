"""Merge multiple heads

Revision ID: 17b8dd8a590f
Revises: 085379b0a22c, b0470a1939d9
Create Date: 2025-10-14 15:38:19.382030

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '17b8dd8a590f'
down_revision: Union[str, None] = ('085379b0a22c', 'b0470a1939d9')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
