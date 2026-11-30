"""add task created_at

Revision ID: a25696a21fd0
Revises: 978f9bf031d3
Create Date: 2026-09-24 11:43:09.319500

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "a25696a21fd0"
down_revision: str | Sequence[str] | None = "978f9bf031d3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    # 第一步先允许为空，避免已有旧任务因为没有 created_at 而升级失败。
    op.add_column("tasks", sa.Column("created_at", sa.DateTime(), nullable=True))

    # 第二步给旧数据补一个创建时间。SQLite 的 CURRENT_TIMESTAMP 使用 UTC 时间。
    op.execute("UPDATE tasks SET created_at = CURRENT_TIMESTAMP WHERE created_at IS NULL")

    # 第三步再把字段改成非空，保证升级后所有任务都有 created_at。
    # batch_alter_table 是为了兼容 SQLite 对 ALTER TABLE 的限制。
    with op.batch_alter_table("tasks") as batch_op:
        batch_op.alter_column(
            "created_at",
            existing_type=sa.DateTime(),
            nullable=False,
        )


def downgrade() -> None:
    """Downgrade schema."""
    # 回退这个版本时，删除本次新增的列。
    op.drop_column("tasks", "created_at")
