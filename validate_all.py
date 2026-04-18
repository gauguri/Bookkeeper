from __future__ import annotations

import json
import os
from decimal import Decimal
from pathlib import Path
from typing import Any

import sqlalchemy as sa


DEFAULT_POSTGRES_URL = "postgresql+psycopg2://bookkeeper:bookkeeper@localhost:5432/bookkeeper"
DEFAULT_SQLSERVER_URL = (
    "mssql+pyodbc://sa:YourStrong!Passw0rd@localhost:1433/bookkeeper"
    "?driver=ODBC+Driver+18+for+SQL+Server&TrustServerCertificate=yes"
)


def _resolve_urls() -> tuple[str, str]:
    pg_url = os.getenv("POSTGRES_URL") or os.getenv("PG_URL") or DEFAULT_POSTGRES_URL
    mssql_url = os.getenv("SQLSERVER_URL") or os.getenv("MSSQL_URL") or DEFAULT_SQLSERVER_URL
    return pg_url, mssql_url


def _get_common_tables(pg_inspector: sa.Inspector, ms_inspector: sa.Inspector, pg_schema: str, ms_schema: str) -> list[str]:
    pg_tables = set(pg_inspector.get_table_names(schema=pg_schema))
    ms_tables = set(ms_inspector.get_table_names(schema=ms_schema))
    return sorted(pg_tables & ms_tables)


def _qualified(table: str, schema: str, dialect: str) -> str:
    if dialect == "postgresql":
        return f'"{schema}"."{table}"'
    return f"[{schema}].[{table}]"


def validate_all(pg_schema: str = "public", ms_schema: str = "dbo") -> int:
    pg_url, mssql_url = _resolve_urls()
    pg_engine = sa.create_engine(pg_url, pool_pre_ping=True)
    ms_engine = sa.create_engine(mssql_url, pool_pre_ping=True)

    pg_inspector = sa.inspect(pg_engine)
    ms_inspector = sa.inspect(ms_engine)
    tables = _get_common_tables(pg_inspector, ms_inspector, pg_schema, ms_schema)

    report: dict[str, Any] = {"tables": {}, "summary": {"count_mismatches": 0, "aggregate_mismatches": 0, "null_mismatches": 0}}

    with pg_engine.connect() as pg_conn, ms_engine.connect() as ms_conn:
        for table in tables:
            pg_name = _qualified(table, pg_schema, "postgresql")
            ms_name = _qualified(table, ms_schema, "mssql")
            entry: dict[str, Any] = {"counts": {}, "aggregates": {}, "nulls": {}}

            pg_count = pg_conn.execute(sa.text(f"SELECT COUNT(*) FROM {pg_name}")).scalar_one()
            ms_count = ms_conn.execute(sa.text(f"SELECT COUNT(*) FROM {ms_name}")).scalar_one()
            entry["counts"] = {"postgres": int(pg_count), "sqlserver": int(ms_count), "match": int(pg_count) == int(ms_count)}
            if not entry["counts"]["match"]:
                report["summary"]["count_mismatches"] += 1

            # Aggregate check on numeric columns.
            pg_columns = {c["name"]: c for c in pg_inspector.get_columns(table, schema=pg_schema)}
            ms_columns = {c["name"]: c for c in ms_inspector.get_columns(table, schema=ms_schema)}
            common_cols = sorted(set(pg_columns) & set(ms_columns))
            numeric_cols = []
            for col in common_cols:
                pg_type_name = str(pg_columns[col]["type"]).lower()
                if any(token in pg_type_name for token in ("int", "numeric", "decimal", "float", "double", "real")):
                    numeric_cols.append(col)

            for col in numeric_cols:
                pg_sum = pg_conn.execute(sa.text(f'SELECT COALESCE(SUM("{col}"), 0) FROM {pg_name}')).scalar_one()
                ms_sum = ms_conn.execute(sa.text(f"SELECT COALESCE(SUM([{col}]), 0) FROM {ms_name}")).scalar_one()
                pg_dec = Decimal(str(pg_sum or 0))
                ms_dec = Decimal(str(ms_sum or 0))
                match = pg_dec == ms_dec
                entry["aggregates"][col] = {"postgres": str(pg_dec), "sqlserver": str(ms_dec), "match": match}
                if not match:
                    report["summary"]["aggregate_mismatches"] += 1

            # Null consistency check on all columns.
            for col in common_cols:
                pg_null = pg_conn.execute(sa.text(f'SELECT COUNT(*) FROM {pg_name} WHERE "{col}" IS NULL')).scalar_one()
                ms_null = ms_conn.execute(sa.text(f"SELECT COUNT(*) FROM {ms_name} WHERE [{col}] IS NULL")).scalar_one()
                match = int(pg_null) == int(ms_null)
                entry["nulls"][col] = {"postgres": int(pg_null), "sqlserver": int(ms_null), "match": match}
                if not match:
                    report["summary"]["null_mismatches"] += 1

            report["tables"][table] = entry
            print(
                f"[CHECK] table={table} "
                f"count_match={entry['counts']['match']} "
                f"agg_mismatch={sum(1 for v in entry['aggregates'].values() if not v['match'])} "
                f"null_mismatch={sum(1 for v in entry['nulls'].values() if not v['match'])}"
            )

    Path("validation_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    total_mismatches = (
        report["summary"]["count_mismatches"]
        + report["summary"]["aggregate_mismatches"]
        + report["summary"]["null_mismatches"]
    )
    print(f"[DONE] mismatches={total_mismatches} report=validation_report.json")
    return 0 if total_mismatches == 0 else 1


if __name__ == "__main__":
    raise SystemExit(validate_all())
