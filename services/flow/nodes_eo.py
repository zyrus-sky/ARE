"""Earth observation (implementation_plan.md §22.3, F6): satellite scenes from public STAC catalogues.

- **Satellite scenes (STAC):** Sentinel-2 or Landsat scenes over a point for a date range, with their cloud cover and
  the links to each band (cloud-optimised GeoTIFFs) and a preview. Searches Earth Search (Element 84's public
  catalogue on AWS, no key); only the point and the dates are sent.
- **Scene previews:** downloads the scenes' preview images (JPEG quicklooks) as files, to look at or to pass on.
- **Index over a site / Change over a site:** band maths (NDVI, NDWI, NDMI, NBR) over a square around a point, read
  as a small window of each Sentinel-2 band file (cloud-optimised GeoTIFFs over HTTPS, with rasterio), with clouds,
  their shadows and cirrus masked by the scene classification band. Gives a time series, or the change between the
  first and the last clear scene, and the index rasters as GeoTIFFs.

Landsat band files on Earth Search sit in a requester-pays bucket (s3://usgs-landsat), so band maths reads
Sentinel-2 only.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from services.flow.core import Ctx, NodeError, Param, Port, node

EARTH_SEARCH = "https://earth-search.aws.element84.com/v1"
COLLECTIONS = [["sentinel-2-l2a", "Sentinel-2 L2A (10 m, 5 days)"], ["landsat-c2-l2", "Landsat 8-9 C2 L2 (30 m, 8-16 days)"]]
BANDS = ("visual", "red", "green", "blue", "nir", "swir16", "swir22", "scl")
MAX_PREVIEW_BYTES = 8 * 1024 * 1024
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
# index: (label, band a, band b), computed as (a - b) / (a + b)
INDICES = {"ndvi": ("NDVI (vegetation)", "nir", "red"), "ndwi": ("NDWI (open water)", "green", "nir"),
           "ndmi": ("NDMI (moisture)", "nir", "swir16"), "nbr": ("NBR (burnt areas)", "nir", "swir22")}
# Sentinel-2 scene classes left out: no data, saturated, cloud shadow, cloud (medium and high), thin cirrus
SCL_MASKED = (0, 1, 3, 8, 9, 10)
MAX_RADIUS_M = 5000
GDAL_ENV = {"GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR", "CPL_VSIL_CURL_ALLOWED_EXTENSIONS": ".tif,.TIF",
            "GDAL_HTTP_MAX_RETRY": "3", "GDAL_HTTP_RETRY_DELAY": "2", "GDAL_HTTP_TIMEOUT": "60"}


def search(lat: float, lon: float, start: str, end: str, collection: str = "sentinel-2-l2a", max_cloud: float = 20,
           limit: int = 12, client=None) -> list[dict]:
    """Scenes over (lat, lon) between two dates, newest first."""
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise NodeError("latitude must be within ±90 and longitude within ±180")
    for d in (start, end):
        if not _DATE.match(d or ""):
            raise NodeError("dates are YYYY-MM-DD")
    if client is None:
        from pystac_client import Client
        client = Client.open(EARTH_SEARCH)
    s = client.search(collections=[collection], intersects={"type": "Point", "coordinates": [lon, lat]},
                      datetime=f"{start}/{end}", query={"eo:cloud_cover": {"lt": float(max_cloud)}},
                      max_items=max(1, min(int(limit), 100)), sortby=[{"field": "properties.datetime", "direction": "desc"}])
    rows = []
    for it in s.items():
        p = it.properties
        row = {"scene": it.id, "datetime": str(p.get("datetime") or it.datetime), "cloud_cover": p.get("eo:cloud_cover"),
               "platform": p.get("platform"), "tile": p.get("grid:code") or p.get("s2:mgrs_tile") or p.get("landsat:wrs_path"),
               "epsg": p.get("proj:epsg"), "lat": lat, "lon": lon, "preview": None}
        thumb = it.assets.get("thumbnail") or it.assets.get("rendered_preview")
        if thumb:
            row["preview"] = thumb.href
        scaling = {}
        for b in BANDS:
            a = it.assets.get(b)
            row[b] = a.href if a else None
            rb = ((getattr(a, "extra_fields", None) or {}).get("raster:bands") or [{}])[0] if a else {}
            if rb.get("scale") is not None:     # stored digital numbers → reflectance (not recorded in the files)
                scaling[b] = [rb["scale"], rb.get("offset") or 0.0]
        row["scaling"] = json.dumps(scaling)
        rows.append(row)
    return rows


def download_previews(ctx: Ctx, rows: list[dict], limit: int):
    """The preview JPEGs of the first ``limit`` scenes, as a files output (Image2D)."""
    import httpx
    folder = ctx.out_dir / "previews"
    folder.mkdir(parents=True, exist_ok=True)
    n = 0
    with httpx.Client(timeout=30, follow_redirects=True, headers={"User-Agent": "ARE/0.1"}) as client:
        for row in rows[:max(0, min(int(limit), 50))]:
            url = str(row.get("preview") or "")
            if not url.startswith("https://"):
                continue
            ctx.check()
            r = client.get(url)
            if r.status_code != 200 or len(r.content) > MAX_PREVIEW_BYTES:
                ctx.log(f"skipped {url[:80]}: HTTP {r.status_code}")
                continue
            name = re.sub(r"[^\w.-]+", "_", str(row.get("scene") or f"scene{n}"))[:100]
            suffix = Path(url.split("?")[0]).suffix.lower()
            (folder / f"{name}{suffix if suffix in ('.jpg', '.jpeg', '.png') else '.jpg'}").write_bytes(r.content)
            n += 1
    ctx.log(f"downloaded {n} preview(s)")
    return ctx.files_artifact(folder, "Image2D")


@node("stac_search", "Satellite scenes (STAC)", "Earth observation",
      "Sentinel-2 or Landsat scenes over a point for a date range, with cloud cover, the band files (cloud-optimised "
      "GeoTIFFs) and the previews of the newest ones; from Earth Search (public, no key; only the point and the dates "
      "are sent).",
      icon="🛰", inputs=[], outputs=[Port("out", "Scenes"), Port("previews", "Previews", "files", data_type="Image2D")],
      params=[Param("lat", "Latitude", "number", required=True), Param("lon", "Longitude", "number", required=True),
              Param("start", "From (YYYY-MM-DD)", "string", required=True), Param("end", "To (YYYY-MM-DD)", "string", required=True),
              Param("collection", "Collection", "select", "sentinel-2-l2a", options=COLLECTIONS),
              Param("max_cloud", "Cloud cover below (%)", "number", 20), Param("limit", "At most", "integer", 12),
              Param("previews", "Previews to download", "integer", 4, help="the newest scenes' quicklooks (JPEG); 0 for none")])
def stac_search(ctx: Ctx, inputs, p):
    import pandas as pd
    try:
        rows = search(float(p.get("lat")), float(p.get("lon")), str(p.get("start") or ""), str(p.get("end") or ""),
                      p.get("collection") or "sentinel-2-l2a", float(p.get("max_cloud") or 20), int(p.get("limit") or 12))
    except (TypeError, ValueError) as e:
        raise NodeError(f"check the settings: {e}") from e
    except NodeError:
        raise
    except Exception as e:                      # the catalogue is down or unreachable
        raise NodeError(f"the STAC search failed: {type(e).__name__}: {str(e)[:200]}") from e
    ctx.log(f"{len(rows)} scene(s) from {EARTH_SEARCH}")
    cols = ["scene", "datetime", "cloud_cover", "platform", "tile", "epsg", "lat", "lon", "preview", *BANDS, "scaling"]
    previews = int(p.get("previews") if p.get("previews") is not None else 4)
    return {"out": ctx.write_df(pd.DataFrame(rows, columns=cols)), "previews": download_previews(ctx, rows, previews)}


@node("stac_previews", "Scene previews", "Earth observation",
      "Downloads the preview image (a JPEG quicklook) of each scene, newest first, as files.",
      icon="🖼", inputs=[Port("in", "Scenes")], outputs=[Port("out", "Previews", "files", data_type="Image2D")],
      params=[Param("limit", "At most", "integer", 6)])
def stac_previews(ctx: Ctx, inputs, p):
    df = ctx.df(inputs["in"])
    if "preview" not in df.columns:
        raise NodeError("the input needs a 'preview' column of image links (from Satellite scenes)")
    return {"out": download_previews(ctx, df.to_dict("records"), int(p.get("limit") or 6))}


# ─── Band maths over a site ───────────────────────────────────────────────────

def _open(href: str):
    """A band file: an HTTPS link (read in windows through HTTP range requests) or a local GeoTIFF."""
    import rasterio
    if not (href.startswith("https://") or Path(href).is_file()):
        raise NodeError(f"band files are read over HTTPS only (Landsat's are in a requester-pays bucket): {href[:80]}")
    return rasterio.open(href)


def read_index(row: dict, index: str, radius_m: float, lat: float | None = None, lon: float | None = None) -> dict:
    """``index`` over the square of half-width ``radius_m`` around the point (the scene's own, unless given), on the
    grid of the finer of its two bands. Returns {"array": float32, NaN where masked; "transform"; "crs"; "clear": the
    share of the site's pixels that are clear; "pixel_m"}."""
    import numpy as np
    import rasterio
    from rasterio.warp import transform as to_crs
    from rasterio.windows import bounds as window_bounds
    from rasterio.windows import from_bounds
    from rasterio.windows import transform as window_transform

    _, band_a, band_b = INDICES[index]
    hrefs = {b: str(row.get(b) or "") for b in (band_a, band_b)}
    if not all(hrefs.values()):
        raise NodeError(f"{row.get('scene')}: no {band_a} and {band_b} band links (Sentinel-2 scenes have them)")
    lat, lon = float(row["lat"] if lat is None else lat), float(row["lon"] if lon is None else lon)
    scaling = json.loads(row.get("scaling") or "{}")
    with rasterio.Env(**GDAL_ENV):
        files = {}
        try:
            for b, h in hrefs.items():
                files[b] = _open(h)
            if row.get("scl"):
                files["scl"] = _open(str(row["scl"]))
            ref = min((files[band_a], files[band_b]), key=lambda f: f.res[0])
            (x,), (y,) = to_crs("EPSG:4326", ref.crs, [lon], [lat])
            win = from_bounds(x - radius_m, y - radius_m, x + radius_m, y + radius_m, ref.transform).round_offsets().round_lengths()
            if win.width < 1 or win.height < 1:
                raise NodeError("the site is smaller than one pixel")
            box, shape = window_bounds(win, ref.transform), (int(win.height), int(win.width))
            # every band on the finer band's grid (nearest neighbour), zero (no data) outside the scene
            raw = {b: f.read(1, window=from_bounds(*box, f.transform), out_shape=shape, boundless=True, fill_value=0)
                   for b, f in files.items()}
            transform, crs, pixel = window_transform(win, ref.transform), ref.crs, float(ref.res[0])
        finally:
            for f in files.values():
                f.close()
    clear = (raw[band_a] != 0) & (raw[band_b] != 0)
    if "scl" in raw:
        clear &= ~np.isin(raw["scl"], SCL_MASKED)
    # The catalogue lists processing baseline 04.00's offset (-0.1: stored = 10000 × reflectance + 1000), but some
    # scenes' files are already harmonised (forest red stored as 260 over the Tapajós, 2026-09): a stored value below
    # the shift would be a negative reflectance, so then the scene's offset was taken out already, for every band.
    notes = []
    harmonised = [k for k in (band_a, band_b) if (s := scaling.get(k, [1, 0]))[1] and s[0] and clear.any()
                  and raw[k][clear].min() < -s[1] / s[0]]
    if harmonised:
        notes.append(f"stored values already harmonised ({', '.join(harmonised)} below the shift); the catalogue's offset not applied")

    def reflectance(k):
        scale, offset = scaling.get(k, [1, 0])
        return raw[k].astype("float32") * scale + (0.0 if harmonised else offset)

    a, b = reflectance(band_a), reflectance(band_b)
    total = a + b
    clear &= np.abs(total) > 1e-6
    out = np.full(shape, np.nan, dtype="float32")
    np.divide(a - b, total, out=out, where=clear)
    return {"array": np.clip(out, -1, 1), "transform": transform, "crs": crs, "clear": float(clear.mean()), "pixel_m": pixel,
            "notes": notes}


def write_raster(path: Path, r: dict, **tags: str) -> None:
    """A float32 GeoTIFF, NaN where masked; ``tags`` (role, index, scene, datetime) tell lenses what it shows."""
    import rasterio
    arr = r["array"]
    with rasterio.open(path, "w", driver="GTiff", width=arr.shape[1], height=arr.shape[0], count=1, dtype="float32",
                       crs=r["crs"], transform=r["transform"], nodata=float("nan"), compress="deflate") as dst:
        dst.write(arr, 1)
        dst.update_tags(**{f"ARE_{k.upper()}": str(v) for k, v in tags.items()})


def _stats(arr) -> dict:
    import numpy as np
    v = arr[np.isfinite(arr)] if arr is not None else np.empty(0)
    if not v.size:
        return {"mean": None, "median": None, "p10": None, "p90": None}
    return {"mean": round(float(v.mean()), 4), "median": round(float(np.median(v)), 4),
            "p10": round(float(np.percentile(v, 10)), 4), "p90": round(float(np.percentile(v, 90)), 4)}


def _number(p: dict, key: str) -> float | None:
    v = p.get(key)
    return None if v in (None, "") else float(v)


def _site(p: dict) -> tuple[str, float, float]:
    """(index, half-width in metres, least clear share) from the settings."""
    index = str(p.get("index") or "ndvi")
    if index not in INDICES:
        raise NodeError(f"unknown index {index!r}; one of {', '.join(INDICES)}")
    radius = float(p.get("radius_m") or 500)
    if not 10 <= radius <= MAX_RADIUS_M:
        raise NodeError(f"the half-width is between 10 m and {MAX_RADIUS_M} m")
    min_clear = float(p.get("min_clear") if p.get("min_clear") is not None else 0.5)
    return index, radius, min(max(min_clear, 0.0), 1.0)


def _scenes(ctx: Ctx, inputs, p) -> list[dict]:
    """The scenes to read, oldest first: the connected scenes, or a Sentinel-2 search from the settings."""
    limit = max(1, min(int(p.get("limit") or 12), 100))
    if inputs.get("in") is not None:
        df = ctx.df(inputs["in"])
        if missing := {"scene", "datetime", "lat", "lon"} - set(df.columns):
            raise NodeError(f"the input needs the columns of Satellite scenes (missing: {', '.join(sorted(missing))})")
        rows = sorted(df.to_dict("records"), key=lambda r: str(r["datetime"]))[-limit:]
    else:
        if _number(p, "lat") is None or _number(p, "lon") is None:
            raise NodeError("set the latitude and longitude, or connect Satellite scenes")
        try:
            rows = search(float(p["lat"]), float(p["lon"]), str(p.get("start") or ""), str(p.get("end") or ""),
                          "sentinel-2-l2a", float(p.get("max_cloud") or 30), limit)
        except (TypeError, ValueError) as e:
            raise NodeError(f"check the settings: {e}") from e
        except NodeError:
            raise
        except Exception as e:                  # the catalogue is down or unreachable
            raise NodeError(f"the STAC search failed: {type(e).__name__}: {str(e)[:200]}") from e
        ctx.log(f"{len(rows)} scene(s) from {EARTH_SEARCH}")
        rows = sorted(rows, key=lambda r: str(r["datetime"]))
    if not rows:
        raise NodeError("no scenes: widen the dates or allow more cloud cover")
    return rows


def _read(ctx: Ctx, row: dict, index: str, radius: float, p) -> dict | None:
    """The index for one scene, or None (logged) when its bands could not be read."""
    ctx.check()
    try:
        r = read_index(row, index, radius, _number(p, "lat"), _number(p, "lon"))
        for note in r["notes"]:
            if f"{row.get('scene')}: {note}" not in ctx.logs:
                ctx.log(f"{row.get('scene')}: {note}")
        return r
    except NodeError as e:
        ctx.log(str(e))
    except Exception as e:                      # unreachable file, a tile without the point, a broken GeoTIFF
        ctx.log(f"{row.get('scene')}: could not read the bands ({type(e).__name__}: {str(e)[:160]})")
    return None


def _file_name(scene: str, suffix: str) -> str:
    return re.sub(r"[^\w.-]+", "_", str(scene))[:100] + suffix


_SITE_PARAMS = [
    Param("index", "Index", "select", "ndvi", options=[[k, v[0]] for k, v in INDICES.items()]),
    Param("radius_m", "Half-width of the site (m)", "number", 500, help=f"a square around the point; at most {MAX_RADIUS_M} m"),
    Param("lat", "Latitude", "number", help="with no scenes connected: the site to search for (otherwise each scene's point)"),
    Param("lon", "Longitude", "number"),
    Param("start", "From (YYYY-MM-DD)", "string", help="with no scenes connected"),
    Param("end", "To (YYYY-MM-DD)", "string"),
    Param("max_cloud", "Scene cloud cover below (%)", "number", 30),
    Param("limit", "Scenes at most", "integer", 12, help="the newest ones"),
    Param("min_clear", "Clear share of the site at least", "number", 0.5,
          help="0–1; scenes with less of the site clear of cloud are listed without values"),
]


@node("eo_index", "Index over a site", "Earth observation",
      "A vegetation, water, moisture or burn index (NDVI, NDWI, NDMI, NBR) over a square around a point, for each "
      "Sentinel-2 scene: its mean, median and spread over the clear pixels (clouds, shadows and cirrus masked by the "
      "scene classification), as a time series, and each scene's index raster (GeoTIFF). Reads only the site's window "
      "of each band file over HTTPS; with no scenes connected, searches Earth Search itself (only the point and dates "
      "are sent).",
      icon="🌿", inputs=[Port("in", "Scenes", optional=True)],
      outputs=[Port("out", "Index by date"), Port("rasters", "Index rasters", "files", data_type="Raster")],
      params=_SITE_PARAMS)
def eo_index(ctx: Ctx, inputs, p):
    import pandas as pd
    index, radius, min_clear = _site(p)
    folder = ctx.out_dir / "rasters"
    folder.mkdir(parents=True, exist_ok=True)
    out = []
    for row in _scenes(ctx, inputs, p):
        rec = {"scene": row["scene"], "datetime": str(row["datetime"]), "index": index, "cloud_cover": row.get("cloud_cover")}
        r = _read(ctx, row, index, radius, p)
        if r is not None and r["clear"] >= min_clear:
            name = _file_name(row["scene"], f"_{index}.tif")
            write_raster(folder / name, r, role="index", index=index, scene=row["scene"], datetime=row["datetime"])
            rec.update(clear_share=round(r["clear"], 3), **_stats(r["array"]), raster=name)
        else:
            rec.update(clear_share=round(r["clear"], 3) if r else None, **_stats(None), raster=None)
        out.append(rec)
    if all(rec["clear_share"] is None for rec in out):
        raise NodeError("no scene's bands could be read: " + (ctx.logs[-1] if ctx.logs else "unknown error"))
    n = sum(rec["mean"] is not None for rec in out)
    ctx.log(f"{INDICES[index][0]} for {n} of {len(out)} scene(s) with at least {min_clear:.0%} of the site clear "
            f"({2 * radius:g} m square)")
    cols = ["scene", "datetime", "index", "cloud_cover", "clear_share", "mean", "median", "p10", "p90", "raster"]
    return {"out": ctx.write_df(pd.DataFrame(out, columns=cols)), "rasters": ctx.files_artifact(folder, "Raster")}


@node("eo_change", "Change over a site", "Earth observation",
      "Compares an index (NDVI, NDWI, NDMI, NBR) between the first and the last Sentinel-2 scene with the site clear: "
      "the change in its mean over the pixels clear in both, the share and area where it fell or rose by more than a "
      "threshold, and the before, after and change rasters (GeoTIFF). Both scenes come from the same tile, so their "
      "pixels line up.",
      icon="🌗", inputs=[Port("in", "Scenes", optional=True)],
      outputs=[Port("out", "Change"), Port("rasters", "Before, after and change", "files", data_type="Raster")],
      params=[*_SITE_PARAMS, Param("threshold", "Counts as a change beyond", "number", 0.1, help="in index units")])
def eo_change(ctx: Ctx, inputs, p):
    import numpy as np
    import pandas as pd
    index, radius, min_clear = _site(p)
    threshold = abs(float(p.get("threshold") if p.get("threshold") is not None else 0.1))
    rows = _scenes(ctx, inputs, p)

    def first_clear(candidates):
        for row in candidates:
            r = _read(ctx, row, index, radius, p)
            if r is not None and r["clear"] >= min_clear:
                return row, r
            if r is not None:
                ctx.log(f"{row['scene']}: {r['clear']:.0%} of the site clear; skipped")
        return None

    before = first_clear(rows)
    if not before:
        raise NodeError("no scene had enough of the site clear: lower the clear share or widen the dates")
    tile = before[0].get("tile")
    later = [r for r in rows[rows.index(before[0]) + 1:] if not tile or r.get("tile") == tile]
    after = first_clear(reversed(later))
    if not after:
        raise NodeError("only one scene had enough of the site clear: widen the dates")
    (row_b, b), (row_a, a) = before, after
    if b["array"].shape != a["array"].shape or b["transform"] != a["transform"]:
        raise NodeError("the two scenes' pixels do not line up")
    diff = a["array"] - b["array"]
    both = np.isfinite(diff)
    n = int(both.sum())
    if not n:
        raise NodeError("the two scenes share no clear pixels over the site")
    ha = a["pixel_m"] ** 2 / 10_000
    fell, rose = int((diff[both] < -threshold).sum()), int((diff[both] > threshold).sum())
    rec = {"index": index, "before_scene": row_b["scene"], "before_date": str(row_b["datetime"]), "after_scene": row_a["scene"],
           "after_date": str(row_a["datetime"]), "before_mean": round(float(b["array"][both].mean()), 4),
           "after_mean": round(float(a["array"][both].mean()), 4), "change_mean": round(float(diff[both].mean()), 4),
           "fell_share": round(fell / n, 4), "rose_share": round(rose / n, 4), "fell_ha": round(fell * ha, 2),
           "rose_ha": round(rose * ha, 2), "pixels_compared": n, "threshold": threshold}
    folder = ctx.out_dir / "rasters"
    folder.mkdir(parents=True, exist_ok=True)
    write_raster(folder / f"before_{index}.tif", b, role="before", index=index, scene=row_b["scene"], datetime=row_b["datetime"])
    write_raster(folder / f"after_{index}.tif", a, role="after", index=index, scene=row_a["scene"], datetime=row_a["datetime"])
    write_raster(folder / f"change_{index}.tif", {**a, "array": diff.astype("float32")}, role="change", index=index,
                 scene=f"{row_b['scene']} → {row_a['scene']}", datetime=f"{row_b['datetime']} → {row_a['datetime']}")
    ctx.log(f"{INDICES[index][0]}: mean {rec['before_mean']} → {rec['after_mean']} between {rec['before_date'][:10]} and "
            f"{rec['after_date'][:10]}; fell by more than {threshold:g} over {rec['fell_ha']} ha, rose over {rec['rose_ha']} ha")
    return {"out": ctx.write_df(pd.DataFrame([rec])), "rasters": ctx.files_artifact(folder, "Raster")}
