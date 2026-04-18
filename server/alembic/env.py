from logging.config import fileConfig

import sqlalchemy as sa
from sqlalchemy import engine_from_config
from sqlalchemy import pool
from sqlalchemy import inspect

from alembic import context
from alembic.script import ScriptDirectory

from app.db import Base, resolve_database_url
from app import models  # noqa: F401

config = context.config
config.set_main_option("sqlalchemy.url", resolve_database_url())

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section) or {},
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        dialect_name = connection.dialect.name
        if dialect_name == "mssql":
            inspector = inspect(connection)
            has_version_table = inspector.has_table("alembic_version")
            if not has_version_table:
                # SQL Server baseline bootstrap: create the latest schema directly
                # and stamp to the current head so fresh installs do not execute
                # historical PostgreSQL-only migration steps.
                Base.metadata.create_all(bind=connection)
                connection.execute(sa.text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY)"))
                script = ScriptDirectory.from_config(config)
                head_revision = script.get_current_head()
                if head_revision:
                    connection.execute(
                        sa.text("INSERT INTO alembic_version (version_num) VALUES (:version_num)"),
                        {"version_num": head_revision},
                    )
                connection.commit()
                return

        context.configure(connection=connection, target_metadata=target_metadata)

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
