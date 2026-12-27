"""approval session id

Revision ID: 39469023578e
Revises: 04316e824020
Create Date: 2026-12-27 22:55:14.717598

注意：checkpoints / writes 表由 LangGraph SqliteSaver 管理，不属于 ORM 元数据，
Alembic 自动生成的 drop_table 已手工移除，避免破坏检查点持久化。
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = '39469023578e'
down_revision = '04316e824020'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('approval_requests', sa.Column('session_id', sa.String(length=64), nullable=True, server_default=''))
    op.create_index(op.f('ix_approval_requests_session_id'), 'approval_requests', ['session_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_approval_requests_session_id'), table_name='approval_requests')
    op.drop_column('approval_requests', 'session_id')
