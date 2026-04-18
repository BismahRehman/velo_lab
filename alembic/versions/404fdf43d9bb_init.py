"""init

Revision ID: 404fdf43d9bb
Revises: ef06293a082d
Create Date: 2026-04-16 14:23:44.818944

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '404fdf43d9bb'
down_revision: Union[str, None] = 'ef06293a082d'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
