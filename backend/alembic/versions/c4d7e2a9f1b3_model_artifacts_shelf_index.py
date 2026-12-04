"""persisted model artifacts, bookshelf ordering index

Revision ID: c4d7e2a9f1b3
Revises: b8e1f3a7c9d2
Create Date: 2026-12-04 12:00:00.000000

Additive only: one new table and one new index. No existing table, column or row is changed or removed
(the old eBay tables and their rows are left as they are). Downgrade removes exactly what upgrade added.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c4d7e2a9f1b3'
down_revision: Union[str, Sequence[str], None] = 'b8e1f3a7c9d2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('model_artifacts',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=64), nullable=False),
    sa.Column('signature', sa.String(length=64), nullable=False),
    sa.Column('format_version', sa.Integer(), nullable=False),
    sa.Column('checksum', sa.String(length=64), nullable=False),
    sa.Column('size_bytes', sa.Integer(), nullable=False),
    sa.Column('payload', sa.LargeBinary(), nullable=False),
    sa.Column('meta', sa.JSON(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_model_artifacts')),
    sa.UniqueConstraint('name', 'signature', name=op.f('uq_model_artifacts_name_signature'))
    )
    op.create_index(op.f('ix_model_artifacts_name'), 'model_artifacts', ['name'], unique=False)
    op.create_index('ix_bookshelf_entries_user_updated', 'bookshelf_entries', ['user_id', 'updated_at'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_bookshelf_entries_user_updated', table_name='bookshelf_entries')
    op.drop_index(op.f('ix_model_artifacts_name'), table_name='model_artifacts')
    op.drop_table('model_artifacts')
