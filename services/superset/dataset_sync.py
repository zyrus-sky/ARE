"""Superset dataset registration and sync.

Registers ARE parquet/CSV datasets as Superset virtual datasets so that
SQL Lab, Chart Builder, and the Embedded SDK can query them directly.

Uses DuckDB as the Superset database connection backing the virtual
datasets — DuckDB can directly query Parquet files over filesystem paths
without an ETL step.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

import requests

from .guest_token import get_service_token

SUPERSET_BASE_URL = os.getenv("SUPERSET_BASE_URL", "http://localhost:8088")

# Cached Superset database connection ID for the DuckDB connection
# (created once on first use)
_DUCKDB_CONNECTION_ID: Optional[int] = None


def get_or_create_duckdb_connection() -> int:
    """Return the Superset database ID for the DuckDB connection.

    Creates it on first call, then caches the ID in-process.

    Returns:
        Superset database connection ID (int).
    """
    global _DUCKDB_CONNECTION_ID
    if _DUCKDB_CONNECTION_ID is not None:
        return _DUCKDB_CONNECTION_ID

    token = get_service_token()
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

    # Check if connection already exists
    resp = requests.get(
        f"{SUPERSET_BASE_URL}/api/v1/database/",
        params={"q": '(filters:!((col:database_name,opr:DatabaseFilter,val:ARE_DuckDB)))'},
        headers=headers,
        timeout=10,
    )
    if resp.status_code == 200:
        results = resp.json().get("result", [])
        if results:
            _DUCKDB_CONNECTION_ID = results[0]["id"]
            return _DUCKDB_CONNECTION_ID

    # Create the DuckDB connection
    resp = requests.post(
        f"{SUPERSET_BASE_URL}/api/v1/database/",
        json={
            "database_name": "ARE_DuckDB",
            "sqlalchemy_uri": "duckdb:///:memory:",
            "expose_in_sqllab": True,
            "allow_file_upload": True,
            "allow_ctas": True,
            "allow_cvas": True,
            "allow_dml": True,
            "extra": '{"engine_params": {"connect_args": {}}}',
        },
        headers=headers,
        timeout=15,
    )
    if resp.status_code not in (200, 201):
        raise RuntimeError(
            f"Failed to create DuckDB connection ({resp.status_code}): {resp.text}"
        )

    _DUCKDB_CONNECTION_ID = resp.json()["id"]
    return _DUCKDB_CONNECTION_ID


def register_dataset(
    file_path: str,
    table_name: Optional[str] = None,
    force_recreate: bool = False,
) -> dict:
    """Register a parquet/CSV file as a Superset virtual dataset.

    The dataset SQL is a DuckDB read_parquet() or read_csv() call that
    lets Superset query the file directly without copying data.

    Args:
        file_path:      Absolute path to the parquet or CSV file.
        table_name:     Optional display name; defaults to the file stem.
        force_recreate: If True, delete any existing dataset with the same
                        name before creating a new one.

    Returns:
        dict with Superset dataset metadata including 'id' and 'table_name'.

    Raises:
        RuntimeError on API errors or unsupported file types.
    """
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"Dataset file not found: {file_path}")

    suffix = path.suffix.lower()
    if suffix not in (".parquet", ".parq", ".csv"):
        raise ValueError(f"Unsupported file type '{suffix}'. Use .parquet or .csv")

    name = table_name or path.stem.replace("-", "_").replace(" ", "_")
    db_id = get_or_create_duckdb_connection()
    token = get_service_token()
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

    if suffix in (".parquet", ".parq"):
        sql = f"SELECT * FROM read_parquet('{file_path}')"
    else:
        sql = f"SELECT * FROM read_csv_auto('{file_path}')"

    if force_recreate:
        _delete_dataset_by_name(name, headers)

    resp = requests.post(
        f"{SUPERSET_BASE_URL}/api/v1/dataset/",
        json={
            "database": db_id,
            "schema": "main",
            "table_name": name,
            "sql": sql,
            "is_managed_externally": False,
        },
        headers=headers,
        timeout=15,
    )
    if resp.status_code not in (200, 201):
        raise RuntimeError(
            f"Dataset registration failed ({resp.status_code}): {resp.text}"
        )

    result = resp.json()
    _log(f"Registered dataset '{name}' (id={result.get('id')}) from {file_path}")
    return result


def list_datasets() -> list[dict]:
    """Return all Superset datasets registered under the ARE DuckDB connection.

    Returns:
        List of dataset metadata dicts (id, table_name, schema, changed_on).
    """
    db_id = get_or_create_duckdb_connection()
    token = get_service_token()
    headers = {"Authorization": f"Bearer {token}"}

    resp = requests.get(
        f"{SUPERSET_BASE_URL}/api/v1/dataset/",
        params={"q": f'(filters:!((col:database,opr:DatasetIsNullOrEmpty,val:{db_id})))'},
        headers=headers,
        timeout=10,
    )
    if resp.status_code != 200:
        return []
    return resp.json().get("result", [])


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _delete_dataset_by_name(name: str, headers: dict) -> None:
    resp = requests.get(
        f"{SUPERSET_BASE_URL}/api/v1/dataset/",
        params={"q": f'(filters:!((col:table_name,opr:DatasetIsNullOrEmpty,val:{name})))'},
        headers=headers,
        timeout=10,
    )
    if resp.status_code != 200:
        return
    for ds in resp.json().get("result", []):
        if ds.get("table_name") == name:
            requests.delete(
                f"{SUPERSET_BASE_URL}/api/v1/dataset/{ds['id']}",
                headers=headers,
                timeout=10,
            )


def _log(msg: str) -> None:
    print(f"[ARE/superset.dataset_sync] {msg}", flush=True)
