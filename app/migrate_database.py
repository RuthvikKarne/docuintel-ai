"""Copy SQLite rows into the configured SQLAlchemy target database.

Set DOCUINTEL_SOURCE_DATABASE_URL to the SQLite database and
DOCUINTEL_DATABASE_URL to PostgreSQL, then run `python -m app.migrate_database`.
This copies tables/rows but does not change file storage or the signing secret.
"""
import os

from sqlalchemy import create_engine, inspect, select

from app.config import get_settings
from app.db import Base
import app.models  # noqa: F401 - register ORM tables


def main() -> None:
    source_url = os.getenv("DOCUINTEL_SOURCE_DATABASE_URL", "sqlite:///./data/docuintel.db")
    target_url = get_settings().database_url
    if source_url == target_url:
        raise SystemExit("Source and target database URLs must be different.")
    source = create_engine(source_url, connect_args={"check_same_thread": False} if source_url.startswith("sqlite") else {})
    target = create_engine(target_url, pool_pre_ping=True)
    Base.metadata.create_all(bind=target, checkfirst=True)
    source_tables = set(inspect(source).get_table_names())
    copied = 0
    try:
        with source.connect() as src, target.begin() as dst:
            for table in Base.metadata.sorted_tables:
                if table.name not in source_tables:
                    continue
                for batch in src.execution_options(yield_per=500).execute(select(table)).mappings().partitions(500):
                    rows = [dict(row) for row in batch]
                    if rows:
                        dst.execute(table.insert(), rows)
                        copied += len(rows)
        print(f"Copied {copied} rows from the configured source to the configured target.")
        print("Verify counts and application behavior before switching traffic or removing the source.")
    finally:
        source.dispose()
        target.dispose()


if __name__ == "__main__":
    main()
