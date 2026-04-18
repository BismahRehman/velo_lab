"""merge_validation_type_and_recipe_share_heads

Revision ID: 0b644f78f9d2
Revises: 1e53aae4154f, 8ba1c1c60991
Create Date: 2025-10-29 21:46:05.019259

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0b644f78f9d2'
down_revision: Union[str, None] = ('1e53aae4154f', '8ba1c1c60991')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
