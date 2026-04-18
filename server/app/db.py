import json
import os
from sqlalchemy import JSON, Text, create_engine
from sqlalchemy.dialects import postgresql
from sqlalchemy.engine import URL
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import declarative_base, sessionmaker
from sqlalchemy.types import TypeDecorator


class ARRAY_COMPAT(TypeDecorator):
    """Cross-dialect array storage.

    Uses native PostgreSQL ARRAY when available, JSON text for SQL Server/SQLite.
    """

    impl = Text
    cache_ok = True

    def __init__(self, item_type: object | None = None):
        super().__init__()
        self.item_type = item_type or Text()

    def load_dialect_impl(self, dialect):
        if dialect.name == "postgresql":
            return dialect.type_descriptor(postgresql.ARRAY(self.item_type))
        return dialect.type_descriptor(Text())

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if dialect.name == "postgresql":
            return value
        return json.dumps(value)

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        if dialect.name == "postgresql":
            return value
        if isinstance(value, str):
            try:
                return json.loads(value)
            except json.JSONDecodeError:
                return value
        return value


# Keep model imports stable while removing PostgreSQL-only JSONB dependency.
JSONB = JSON


def _build_default_sqlserver_url() -> str:
    host = os.getenv("DB_HOST", "localhost")
    port = os.getenv("DB_PORT", "1433")
    database = os.getenv("DB_NAME", "bookkeeper")
    username = os.getenv("DB_USER", "sa")
    password = os.getenv("DB_PASSWORD", "YourStrong!Passw0rd")
    return str(
        URL.create(
            "mssql+pyodbc",
            username=username,
            password=password,
            host=host,
            port=int(port),
            database=database,
            query={
                "driver": os.getenv("SQLSERVER_DRIVER", "ODBC Driver 18 for SQL Server"),
                "TrustServerCertificate": "yes",
            },
        )
    )


def resolve_database_url() -> str:
    backend = (os.getenv("DB_BACKEND") or "").strip().lower()
    explicit = os.getenv("DATABASE_URL")
    if backend == "sqlserver":
        explicit_sqlserver = os.getenv("SQLSERVER_URL")
        if explicit_sqlserver:
            return explicit_sqlserver
        if explicit and explicit.startswith("mssql+"):
            return explicit
        return _build_default_sqlserver_url()
    if explicit:
        return explicit
    return "postgresql+psycopg2://bookkeeper:bookkeeper@db:5432/bookkeeper"


DATABASE_URL = resolve_database_url()
connect_args = {}
engine_kwargs = {"pool_pre_ping": True}
if DATABASE_URL.startswith("mssql+pyodbc"):
    connect_args = {"TrustServerCertificate": "yes"}
    engine_kwargs["fast_executemany"] = True

engine = create_engine(DATABASE_URL, connect_args=connect_args, **engine_kwargs)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@compiles(JSONB, "sqlite")
def _compile_jsonb_sqlite(_type, _compiler, **_kw):
    return "TEXT"


@compiles(JSONB, "mssql")
def _compile_jsonb_mssql(_type, _compiler, **_kw):
    return "NVARCHAR(MAX)"
