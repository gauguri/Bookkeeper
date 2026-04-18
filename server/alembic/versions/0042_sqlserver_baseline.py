"""sql server baseline bootstrap

Revision ID: 0042_sqlserver_baseline
Revises: 0041_supplier_vendor_number
Create Date: 2026-04-17 10:20:00.000000

"""

from alembic import op
import sqlalchemy as sa

from app.db import Base


revision = "0042_sqlserver_baseline"
down_revision = "0041_supplier_vendor_number"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "mssql":
        Base.metadata.create_all(bind=bind, checkfirst=True)


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "mssql":
        Base.metadata.drop_all(bind=bind, checkfirst=True)
