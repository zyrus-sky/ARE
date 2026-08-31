"""Bring data in: files, URLs and database tables, each materialised as Parquet and profiled."""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import sqlite3
import urllib.parse
from pathlib import Path
from typing import Any

import httpx

from services.common.are_types import DatasetInfo, DatasetSource
from services.data import engine
from services.data.catalog import Catalog, new_id, now
from services.data.expr import quote_ident, quote_str

log = logging.getLogger(__name__)

FORMATS = {".csv": "csv", ".tsv": "tsv", ".tab": "tsv", ".txt": "csv", ".xlsx": "xlsx", ".xlsm": "xlsx",
           ".parquet": "parquet", ".pq": "parquet", ".json": "json", ".jsonl": "jsonl", ".ndjson": "jsonl",
           ".geojson": "geojson"}
DB_FORMATS = {".sqlite": "sqlite", ".sqlite3": "sqlite", ".db": "sqlite", ".duckdb": "duckdb"}
MAX_URL_BYTES = int(os.environ.get("ARE_MAX_URL_MB", "1024")) * 1024 * 1024
_CONTENT_TYPES = {"text/csv": "csv", "text/tab-separated-values": "tsv", "application/json": "json",
                  "application/geo+json": "geojson", "application/x-ndjson": "jsonl",
                  "application/vnd.apache.parquet": "parquet", "application/x-parquet": "parquet",
                  "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "xlsx"}
_SELECT_RE = re.compile(r"^\s*(select|with)\b", re.I)


class IngestError(ValueError):
    pass


def detect_format(path: Path | str) -> str:
    ext = Path(str(path)).suffix.lower()
    if ext in FORMATS:
        return FORMATS[ext]
    if ext in DB_FORMATS:
        return DB_FORMATS[ext]
    raise IngestError(f"unsupported file type '{ext or '(none)'}'; supported: "
                      + ", ".join(sorted({*FORMATS, *DB_FORMATS})))


# ─── format readers → Parquet ────────────────────────────────────────────────

def _copy(con, select_sql: str, out: Path) -> None:
    con.execute(f"COPY ({select_sql}) TO {quote_str(str(out))} (FORMAT parquet, COMPRESSION zstd)")


def _from_pandas(con, df, out: Path) -> None:
    df.columns = [str(c) if str(c).strip() else f"column_{i + 1}" for i, c in enumerate(df.columns)]
    con.register("frame", df)
    _copy(con, "SELECT * FROM frame", out)
    con.unregister("frame")


def file_to_parquet(src: Path, fmt: str, out: Path, sheet: str | None = None) -> None:
    import pandas as pd

    con = engine.connect()
    try:
        p = quote_str(str(src))
        if fmt in ("csv", "tsv"):
            delim = ", delim='\\t'" if fmt == "tsv" else ""
            try:
                _copy(con, f"SELECT * FROM read_csv({p}, auto_detect=true, sample_size=100000{delim})", out)
            except duckdb_errors() as e:
                log.info("DuckDB CSV reader failed (%s); retrying with pandas", e)
                df = _read_csv_pandas(src, "\t" if fmt == "tsv" else None)
                _from_pandas(con, df, out)
        elif fmt == "parquet":
            _copy(con, f"SELECT * FROM read_parquet({p})", out)
        elif fmt in ("json", "jsonl"):
            try:
                _copy(con, f"SELECT * FROM read_json_auto({p})", out)
            except duckdb_errors():
                _from_pandas(con, pd.read_json(src, lines=fmt == "jsonl"), out)
        elif fmt == "xlsx":
            _from_pandas(con, pd.read_excel(src, sheet_name=sheet or 0, engine="openpyxl"), out)
        elif fmt == "geojson":
            _from_pandas(con, _geojson_frame(src), out)
        else:
            raise IngestError(f"'{fmt}' files are imported as databases (choose a table)")
    finally:
        con.close()


def duckdb_errors():
    import duckdb
    return (duckdb.Error,)


def _read_csv_pandas(src: Path, sep: str | None):
    import pandas as pd
    for enc in ("utf-8", "utf-8-sig", "latin-1"):
        try:
            return pd.read_csv(src, sep=sep, engine="python", encoding=enc)
        except UnicodeDecodeError:
            continue
    raise IngestError("could not decode the file as UTF-8 or Latin-1")


def _geojson_frame(src: Path):
    import pandas as pd
    data = json.loads(src.read_text(encoding="utf-8"))
    features = data.get("features") if isinstance(data, dict) and data.get("type") == "FeatureCollection" else \
        [data] if isinstance(data, dict) and data.get("type") == "Feature" else None
    if features is None:
        raise IngestError("not a GeoJSON Feature or FeatureCollection")
    rows = []
    for f in features:
        geom = f.get("geometry") or {}
        props = {k: (json.dumps(v) if isinstance(v, (dict, list)) else v) for k, v in (f.get("properties") or {}).items()}
        lon, lat = _centroid(geom.get("coordinates"))
        rows.append({**props, "geometry_type": geom.get("type"), "geometry": json.dumps(geom) if geom else None,
                     "lon": lon, "lat": lat})
    return pd.DataFrame(rows)


def _centroid(coords: Any) -> tuple[float | None, float | None]:
    xs: list[float] = []
    ys: list[float] = []

    def walk(c):
        if isinstance(c, (list, tuple)) and len(c) >= 2 and all(isinstance(v, (int, float)) for v in c[:2]):
            xs.append(float(c[0]))
            ys.append(float(c[1]))
        elif isinstance(c, (list, tuple)):
            for x in c:
                walk(x)
    walk(coords)
    return (sum(xs) / len(xs), sum(ys) / len(ys)) if xs else (None, None)


def excel_sheets(src: Path) -> list[str]:
    from openpyxl import load_workbook
    wb = load_workbook(src, read_only=True)
    try:
        return list(wb.sheetnames)
    finally:
        wb.close()


# ─── databases ───────────────────────────────────────────────────────────────

def _db_kind(database: str) -> str:
    if "://" in database:
        return "sqlalchemy"
    return detect_format(database)


def redact(database: str) -> str:
    if "://" not in database:
        return database
    from sqlalchemy.engine import make_url
    return make_url(database).render_as_string(hide_password=True)


def db_tables(database: str) -> list[str]:
    kind = _db_kind(database)
    if kind == "sqlite":
        with sqlite3.connect(f"file:{Path(database).as_posix()}?mode=ro", uri=True) as c:
            return [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type IN ('table', 'view') ORDER BY name")]
    if kind == "duckdb":
        import duckdb
        con = duckdb.connect(database, read_only=True)
        try:
            return [r[0] for r in con.execute("SELECT table_name FROM information_schema.tables ORDER BY 1").fetchall()]
        finally:
            con.close()
    from sqlalchemy import create_engine, inspect
    try:
        eng = create_engine(database)
    except Exception as e:  # missing driver, bad URL
        raise IngestError(f"cannot open database: {e}") from e
    try:
        insp = inspect(eng)
        return sorted([*insp.get_table_names(), *insp.get_view_names()])
    finally:
        eng.dispose()


def db_to_parquet(database: str, out: Path, table: str | None, query: str | None) -> None:
    if bool(table) == bool(query):
        raise IngestError("give either a table or a query")
    if query and not _SELECT_RE.match(query):
        raise IngestError("only SELECT queries can be imported")
    kind = _db_kind(database)
    con = engine.connect()
    try:
        if kind == "duckdb":
            import duckdb
            src = duckdb.connect(database, read_only=True)
            try:
                sql = query or f"SELECT * FROM {quote_ident(table)}"
                src.execute(f"COPY ({sql}) TO {quote_str(str(out))} (FORMAT parquet, COMPRESSION zstd)")
            finally:
                src.close()
            return
        import pandas as pd
        if kind == "sqlite":
            with sqlite3.connect(f"file:{Path(database).as_posix()}?mode=ro", uri=True) as c:
                df = pd.read_sql_query(query or f"SELECT * FROM {quote_ident(table)}", c)
        else:
            from sqlalchemy import create_engine, text
            eng = create_engine(database)
            try:
                with eng.connect() as c:
                    df = pd.read_sql_query(text(query) if query else text(f"SELECT * FROM {quote_ident(table)}"), c)
            finally:
                eng.dispose()
        _from_pandas(con, df, out)
    finally:
        con.close()


# ─── URLs ────────────────────────────────────────────────────────────────────

def download(url: str, dest_dir: Path) -> tuple[Path, str]:
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise IngestError("only http(s) URLs can be imported")
    name = Path(parts.path).name or "download"
    with httpx.Client(timeout=60, follow_redirects=True, headers={"User-Agent": "ARE-data/0.1"}) as client:
        with client.stream("GET", url) as resp:
            if resp.status_code >= 400:
                raise IngestError(f"HTTP {resp.status_code} from {parts.netloc}")
            try:
                fmt = detect_format(name)
            except IngestError:
                ctype = resp.headers.get("content-type", "").split(";")[0].strip().lower()
                fmt = _CONTENT_TYPES.get(ctype, "csv")
                name = f"{Path(name).stem or 'download'}.{fmt}"
            dest = dest_dir / name
            size = 0
            with open(dest, "wb") as f:
                for chunk in resp.iter_bytes():
                    size += len(chunk)
                    if size > MAX_URL_BYTES:
                        raise IngestError(f"download exceeds {MAX_URL_BYTES // (1024 * 1024)} MB")
                    f.write(chunk)
    return dest, fmt


# ─── catalog entries ─────────────────────────────────────────────────────────

def finalize(catalog: Catalog, dataset_id: str, *, name: str, kind: str, fmt: str, source: DatasetSource,
             description: str = "", tags: list[str] | None = None, created_at: str | None = None) -> DatasetInfo:
    """Read back the Parquet file: schema, row count, size, profile, geo columns."""
    out = catalog.parquet_path(dataset_id)
    con = engine.connect()
    try:
        src = engine.parquet_source(out)
        columns = engine.columns_of(con, src)
        rows = con.execute(f"SELECT count(*) FROM {src}").fetchone()[0]
        prof = engine.profile(con, src, columns, rows)
    finally:
        con.close()
    geometry = "geometry" if fmt == "geojson" and any(c.name == "geometry" for c in columns) else None
    info = DatasetInfo(
        id=dataset_id, name=name, description=description, kind=kind, format=fmt, source=source, columns=columns,
        row_count=int(rows), size_bytes=out.stat().st_size, tags=tags or [], profile=prof,
        geo=engine.detect_geo(columns, prof, geometry), created_at=created_at or now(), updated_at=now(),
    )
    return catalog.put(info)


def import_file(catalog: Catalog, path: Path, *, name: str | None = None, kind: str = "file", sheet: str | None = None,
                tags: list[str] | None = None, description: str = "", keep_source: bool = True) -> list[DatasetInfo]:
    """A local file → one dataset (Excel: one per sheet unless ``sheet`` is given)."""
    if not path.is_file():
        raise IngestError(f"file not found: {path}")
    fmt = detect_format(path)
    if fmt in ("sqlite", "duckdb"):
        raise IngestError("this is a database file: import it from the Database tab and choose a table")
    sheets = [sheet] if sheet or fmt != "xlsx" else excel_sheets(path)
    out_infos = []
    for sh in sheets:
        ds_id = new_id()
        catalog.dir_for(ds_id).mkdir(parents=True, exist_ok=True)
        try:
            file_to_parquet(path, fmt, catalog.parquet_path(ds_id), sh)
            base = name or path.stem
            out_infos.append(finalize(
                catalog, ds_id, name=f"{base} — {sh}" if sh and len(sheets) > 1 else base, kind=kind, fmt=fmt,
                source=DatasetSource(kind=kind, path=str(path) if keep_source else None, sheet=sh),
                description=description, tags=tags))
        except Exception:
            shutil.rmtree(catalog.dir_for(ds_id), ignore_errors=True)
            raise
    return out_infos


def import_folder(catalog: Catalog, folder: Path, tags: list[str] | None = None) -> tuple[list[DatasetInfo], list[str]]:
    if not folder.is_dir():
        raise IngestError(f"folder not found: {folder}")
    done, skipped = [], []
    for p in sorted(folder.iterdir()):
        if not p.is_file():
            continue
        try:
            fmt = detect_format(p)
        except IngestError:
            continue
        if fmt in ("sqlite", "duckdb"):
            skipped.append(f"{p.name}: database file (import from the Database tab)")
            continue
        try:
            done += import_file(catalog, p, tags=tags)
        except Exception as e:  # one bad file must not stop the folder
            skipped.append(f"{p.name}: {e}")
    return done, skipped


def import_url(catalog: Catalog, url: str, *, name: str | None = None, tags: list[str] | None = None) -> list[DatasetInfo]:
    ds_id = new_id()
    tmp = catalog.dir_for(ds_id) / "download"
    tmp.mkdir(parents=True, exist_ok=True)
    try:
        path, fmt = download(url, tmp)
        file_to_parquet(path, fmt, catalog.parquet_path(ds_id))
        info = finalize(catalog, ds_id, name=name or Path(urllib.parse.urlsplit(url).path).stem or "download",
                        kind="url", fmt=fmt, source=DatasetSource(kind="url", url=url), tags=tags)
        shutil.rmtree(tmp, ignore_errors=True)
        return [info]
    except Exception:
        shutil.rmtree(catalog.dir_for(ds_id), ignore_errors=True)
        raise


def import_database(catalog: Catalog, database: str, *, table: str | None = None, query: str | None = None,
                    name: str | None = None, tags: list[str] | None = None) -> list[DatasetInfo]:
    ds_id = new_id()
    catalog.dir_for(ds_id).mkdir(parents=True, exist_ok=True)
    try:
        db_to_parquet(database, catalog.parquet_path(ds_id), table, query)
        fmt = "sql" if "://" in database else _db_kind(database)
        return [finalize(catalog, ds_id, name=name or table or "query", kind="database", fmt=fmt,
                         source=DatasetSource(kind="database", database=redact(database), table=table,
                                              query_spec={"sql": query} if query else None), tags=tags)]
    except Exception:
        shutil.rmtree(catalog.dir_for(ds_id), ignore_errors=True)
        raise


def refresh(catalog: Catalog, info: DatasetInfo, database: str | None = None) -> DatasetInfo:
    """Re-import from the original source into the same id (keeps name, tags, description)."""
    src = info.source
    tmp_out = catalog.dir_for(info.id) / "refresh.parquet"
    if src.kind in ("file", "upload", "sample"):
        if not src.path or not Path(src.path).is_file():
            raise IngestError("the original file is no longer available")
        file_to_parquet(Path(src.path), info.format, tmp_out, src.sheet)
    elif src.kind == "url" and src.url:
        tmp_dir = catalog.dir_for(info.id) / "download"
        tmp_dir.mkdir(exist_ok=True)
        path, fmt = download(src.url, tmp_dir)
        file_to_parquet(path, fmt, tmp_out)
        shutil.rmtree(tmp_dir, ignore_errors=True)
    elif src.kind == "database":
        target = database or src.database
        if not target or "***" in target:
            raise IngestError("re-enter the database connection (passwords are not stored)")
        db_to_parquet(target, tmp_out, src.table, (src.query_spec or {}).get("sql"))
    else:
        raise IngestError(f"{src.kind} datasets cannot be refreshed from a source")
    os.replace(tmp_out, catalog.parquet_path(info.id))
    return finalize(catalog, info.id, name=info.name, kind=info.kind, fmt=info.format, source=info.source,
                    description=info.description, tags=info.tags, created_at=info.created_at)
