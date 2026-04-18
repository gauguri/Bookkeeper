from __future__ import annotations

import json
import os
from collections import defaultdict, deque
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    LargeBinary,
    MetaData,
    Numeric,
    PrimaryKeyConstraint,
    String,
    Table,
    Text,
    Time,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import ARRAY as PG_ARRAY
from sqlalchemy.dialects.postgresql import JSONB as PG_JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError


DEFAULT_POSTGRES_URL = "postgresql+psycopg2://bookkeeper:bookkeeper@localhost:5432/bookkeeper"
DEFAULT_SQLSERVER_URL = (
    "mssql+pyodbc://sa:YourStrong!Passw0rd@localhost:1433/bookkeeper"
    "?driver=ODBC+Driver+18+for+SQL+Server&TrustServerCertificate=yes"
)
BATCH_SIZE = 1000


def _resolve_urls() -> tuple[str, str]:
    pg_url = os.getenv("POSTGRES_URL") or os.getenv("PG_URL") or DEFAULT_POSTGRES_URL
    mssql_url = os.getenv("SQLSERVER_URL") or os.getenv("MSSQL_URL") or DEFAULT_SQLSERVER_URL
    return pg_url, mssql_url


def _make_engines() -> tuple[Engine, Engine]:
    pg_url, mssql_url = _resolve_urls()
    pg_engine = sa.create_engine(pg_url, pool_pre_ping=True)
    mssql_engine = sa.create_engine(mssql_url, pool_pre_ping=True, fast_executemany=True)
    return pg_engine, mssql_engine


def _table_graph(inspector: sa.Inspector, schema: str) -> tuple[dict[str, set[str]], list[str]]:
    graph: dict[str, set[str]] = defaultdict(set)
    all_tables = inspector.get_table_names(schema=schema)
    for table_name in all_tables:
        graph.setdefault(table_name, set())
        for fk in inspector.get_foreign_keys(table_name, schema=schema):
            referred = fk.get("referred_table")
            if referred and referred != table_name:
                graph[table_name].add(referred)

    # Kahn topological sort with cycle-safe fallback.
    in_degree: dict[str, int] = {name: 0 for name in graph}
    for name, deps in graph.items():
        for dep in deps:
            if dep in in_degree:
                in_degree[name] += 1

    queue = deque(sorted([name for name, degree in in_degree.items() if degree == 0]))
    ordered: list[str] = []
    reverse: dict[str, set[str]] = defaultdict(set)
    for name, deps in graph.items():
        for dep in deps:
            reverse[dep].add(name)

    while queue:
        current = queue.popleft()
        ordered.append(current)
        for follower in sorted(reverse.get(current, set())):
            in_degree[follower] -= 1
            if in_degree[follower] == 0:
                queue.append(follower)

    if len(ordered) < len(graph):
        leftovers = [name for name in graph if name not in ordered]
        ordered.extend(sorted(leftovers))
    return graph, ordered


def _write_dependency_graph(graph: dict[str, set[str]], ordered: list[str]) -> None:
    lines = ["# Table Dependency Graph", ""]
    lines.append("## Topological Order")
    for idx, table in enumerate(ordered, start=1):
        lines.append(f"{idx}. {table}")
    lines.append("")
    lines.append("## Edges")
    for table in sorted(graph):
        deps = sorted(graph[table])
        if deps:
            lines.append(f"- {table} -> {', '.join(deps)}")
        else:
            lines.append(f"- {table} -> (none)")
    Path("db_dependency_graph.md").write_text("\n".join(lines), encoding="utf-8")


def _convert_type(col_type: Any) -> Any:
    # PostgreSQL-specific types
    if isinstance(col_type, PG_UUID):
        return String(36)
    if isinstance(col_type, PG_JSONB):
        return sa.UnicodeText()
    if isinstance(col_type, PG_ARRAY):
        return sa.UnicodeText()

    # Generic conversions requested for SQL Server target.
    if isinstance(col_type, sa.JSON):
        return sa.UnicodeText()
    if isinstance(col_type, Boolean):
        return Boolean()
    if isinstance(col_type, DateTime):
        return DateTime()
    if isinstance(col_type, Date):
        return Date()
    if isinstance(col_type, Time):
        return Time()
    if isinstance(col_type, Numeric):
        return Numeric(col_type.precision, col_type.scale)
    if isinstance(col_type, sa.Integer):
        return sa.Integer()
    if isinstance(col_type, sa.BigInteger):
        return sa.BigInteger()
    if isinstance(col_type, sa.SmallInteger):
        return sa.SmallInteger()
    if isinstance(col_type, String):
        return String(col_type.length)
    if isinstance(col_type, Text):
        return Text()
    if isinstance(col_type, LargeBinary):
        return LargeBinary()
    return col_type.as_generic() if hasattr(col_type, "as_generic") else col_type


def _clone_table(source: Table, metadata: MetaData, schema: str) -> Table:
    constraints: list[Any] = []
    columns: list[Column] = []
    for column in source.columns:
        fk_args = []
        for fk in column.foreign_keys:
            target = f"{fk.column.table.name}.{fk.column.name}"
            fk_args.append(ForeignKey(target, ondelete=fk.ondelete, onupdate=fk.onupdate))
        new_col = Column(
            column.name,
            _convert_type(column.type),
            *fk_args,
            nullable=column.nullable,
            primary_key=column.primary_key,
            autoincrement=column.autoincrement,
        )
        columns.append(new_col)

    # Preserve PK/unique/check constraints where possible.
    for constraint in source.constraints:
        if isinstance(constraint, PrimaryKeyConstraint):
            constraints.append(PrimaryKeyConstraint(*[col.name for col in constraint.columns], name=constraint.name))
        elif isinstance(constraint, UniqueConstraint):
            constraints.append(UniqueConstraint(*[col.name for col in constraint.columns], name=constraint.name))
        elif isinstance(constraint, CheckConstraint):
            constraints.append(CheckConstraint(str(constraint.sqltext), name=constraint.name))

    table = Table(source.name, metadata, *columns, *constraints, schema=schema)
    for index in source.indexes:
        Index(index.name, *[table.c[col.name] for col in index.columns], unique=index.unique)
    return table


def _serialize_value(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, Decimal):
        return value
    if isinstance(value, (datetime, date)):
        return value
    return value


def _copy_table_data(
    pg_conn: sa.Connection,
    mssql_conn: sa.Connection,
    source: Table,
    target: Table,
    *,
    batch_size: int,
) -> tuple[int, int]:
    copied = 0
    errors = 0

    cursor = pg_conn.execute(sa.select(source))
    while True:
        chunk = cursor.fetchmany(batch_size)
        if not chunk:
            break
        payload = []
        for row in chunk:
            mapped = {col: _serialize_value(value) for col, value in row._mapping.items()}
            payload.append(mapped)
        try:
            mssql_conn.execute(target.insert(), payload)
            copied += len(payload)
        except SQLAlchemyError as exc:
            errors += len(payload)
            print(f"[WARN] insert failed for table={target.name} chunk={len(payload)} err={exc}")
            continue
    return copied, errors


def migrate_all(schema: str = "public", target_schema: str = "dbo") -> int:
    pg_engine, mssql_engine = _make_engines()
    pg_inspector = sa.inspect(pg_engine)
    graph, ordered_tables = _table_graph(pg_inspector, schema=schema)
    _write_dependency_graph(graph, ordered_tables)

    print(f"[INFO] source_schema={schema} target_schema={target_schema} tables={len(ordered_tables)}")

    source_metadata = MetaData(schema=schema)
    source_metadata.reflect(bind=pg_engine, schema=schema, only=ordered_tables)
    target_metadata = MetaData(schema=target_schema)
    table_map: dict[str, Table] = {}
    for table_name in ordered_tables:
        source_table = source_metadata.tables.get(f"{schema}.{table_name}") or source_metadata.tables.get(table_name)
        if not source_table:
            continue
        table_map[table_name] = _clone_table(source_table, target_metadata, target_schema)

    with mssql_engine.begin() as conn:
        target_metadata.drop_all(bind=conn, checkfirst=True)
        target_metadata.create_all(bind=conn, checkfirst=True)

    results: list[dict[str, Any]] = []
    with pg_engine.connect() as pg_conn, mssql_engine.begin() as mssql_conn:
        for table_name in ordered_tables:
            source_table = source_metadata.tables.get(f"{schema}.{table_name}") or source_metadata.tables.get(table_name)
            target_table = table_map.get(table_name)
            if not source_table or not target_table:
                continue
            try:
                copied, errors = _copy_table_data(
                    pg_conn,
                    mssql_conn,
                    source_table,
                    target_table,
                    batch_size=BATCH_SIZE,
                )
                print(f"[OK] table={table_name} copied={copied} errors={errors}")
                results.append({"table": table_name, "copied": copied, "errors": errors})
            except Exception as exc:  # noqa: BLE001
                print(f"[ERROR] table={table_name} err={exc}")
                results.append({"table": table_name, "copied": 0, "errors": -1, "error": str(exc)})
                continue

    Path("migration_report.json").write_text(json.dumps(results, indent=2, default=str), encoding="utf-8")
    failed = len([row for row in results if row.get("errors", 0) not in (0,)])
    print(f"[DONE] tables={len(results)} failed={failed} report=migration_report.json graph=db_dependency_graph.md")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(migrate_all())
