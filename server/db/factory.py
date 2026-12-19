"""Repository factory selecting SQLite or DynamoDB via HELIOS_DB_BACKEND. OWNER: Person B."""
from __future__ import annotations

import os
from pathlib import Path

from .repository import HeliosRepository
from .sqlite_repo import SQLiteRepository


def get_repository(
    backend: str | None = None,
    sqlite_path: str | Path | None = None,
    ddb_prefix: str | None = None,
    ddb_region: str | None = None,
    ddb_endpoint_url: str | None = None,
) -> HeliosRepository:
    """Instantiate the configured repository backend (`sqlite` or `dynamodb`)."""
    chosen = (backend or os.environ.get("HELIOS_DB_BACKEND", "sqlite")).strip().lower()
    if chosen == "sqlite":
        path = sqlite_path or os.environ.get("HELIOS_SQLITE_PATH", "data/helios.sqlite")
        return SQLiteRepository(db_path=path)
    if chosen == "dynamodb":
        from .dynamodb_repo import DynamoDBRepository

        prefix = ddb_prefix or os.environ.get("HELIOS_DDB_PREFIX", "helios_")
        region = ddb_region or os.environ.get("AWS_REGION", os.environ.get("AWS_DEFAULT_REGION", "us-east-1"))
        endpoint = ddb_endpoint_url or os.environ.get("HELIOS_DDB_ENDPOINT_URL") or None
        return DynamoDBRepository(table_prefix=prefix, region_name=region, endpoint_url=endpoint)
    raise ValueError(f"Unsupported HELIOS_DB_BACKEND={chosen!r}; expected 'sqlite' or 'dynamodb'.")
