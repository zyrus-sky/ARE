"""Earth observation (implementation_plan.md §22.3, F6): satellite scenes from public STAC catalogues.

- **Satellite scenes (STAC):** Sentinel-2 or Landsat scenes over a point for a date range, with their cloud cover and
  the links to each band (cloud-optimised GeoTIFFs) and a preview. Searches Earth Search (Element 84's public
  catalogue on AWS, no key); only the point and the dates are sent.
- **Scene previews:** downloads the scenes' preview images (JPEG quicklooks) as files, to look at or to pass on.

The band files themselves are large; reading a window of them (NDVI, change over a site) needs rasterio, which is
not installed yet.
"""

from __future__ import annotations

import re
from pathlib import Path

from services.flow.core import Ctx, NodeError, Param, Port, node

EARTH_SEARCH = "https://earth-search.aws.element84.com/v1"
COLLECTIONS = [["sentinel-2-l2a", "Sentinel-2 L2A (10 m, 5 days)"], ["landsat-c2-l2", "Landsat 8-9 C2 L2 (30 m, 8-16 days)"]]
BANDS = ("visual", "red", "green", "blue", "nir", "swir16", "scl")
MAX_PREVIEW_BYTES = 8 * 1024 * 1024
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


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
        for b in BANDS:
            a = it.assets.get(b)
            row[b] = a.href if a else None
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
    cols = ["scene", "datetime", "cloud_cover", "platform", "tile", "epsg", "lat", "lon", "preview", *BANDS]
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
