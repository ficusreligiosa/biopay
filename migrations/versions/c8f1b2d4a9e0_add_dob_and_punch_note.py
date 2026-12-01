"""add employee date_of_birth and attendance_log note

Revision ID: c8f1b2d4a9e0
Revises: abe3aeb2b42c
Create Date: 2026-12-01 16:45:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = 'c8f1b2d4a9e0'
down_revision = 'abe3aeb2b42c'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('employees', schema=None) as batch_op:
        batch_op.add_column(sa.Column('date_of_birth', sa.Date(), nullable=True))
    with op.batch_alter_table('attendance_logs', schema=None) as batch_op:
        batch_op.add_column(sa.Column('note', sa.String(length=255), nullable=True))


def downgrade():
    with op.batch_alter_table('attendance_logs', schema=None) as batch_op:
        batch_op.drop_column('note')
    with op.batch_alter_table('employees', schema=None) as batch_op:
        batch_op.drop_column('date_of_birth')
