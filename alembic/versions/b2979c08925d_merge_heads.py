"""merge heads

Revision ID: b2979c08925d
Revises: e9bc1933a773, 085379b0a22c
Create Date: 2025-10-01 18:34:48.900835

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b2979c08925d'
down_revision: Union[str, None] = ('e9bc1933a773', '085379b0a22c')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
