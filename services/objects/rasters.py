"""Rasters for the Globe lens (implementation_plan.md §5 demo 1): an object's index and change GeoTIFFs (from Index
over a site and Change over a site) as coloured PNGs with their corners in longitude and latitude, so the map can
drape them over the site. The colours are fixed per index, so two dates compare by eye; masked pixels are clear.
"""

from __future__ import annotations

import io
from pathlib import Path

# (min, max, colour stops from min to max) per what the raster shows
_VEG = ["#a6611a", "#dfc27d", "#f5f5dc", "#80cdc1", "#1a9641", "#00532c"]
_WATER = ["#8c510a", "#d8b365", "#f6e8c3", "#c7eae5", "#5ab4ac", "#01665e"]
_CHANGE = ["#ca0020", "#f4a582", "#f7f7f7", "#a6dba0", "#1a9641"]
SCALES = {"ndvi": (0.0, 1.0, _VEG), "ndmi": (-0.5, 0.7, _VEG), "nbr": (-0.5, 1.0, _VEG), "ndwi": (-1.0, 1.0, _WATER)}
CHANGE_RANGE = 0.5


def _rgb(hex_: str) -> tuple[int, int, int]:
    return int(hex_[1:3], 16), int(hex_[3:5], 16), int(hex_[5:7], 16)


def describe(path: Path) -> dict:
    """What the raster shows (from the tags Index/Change over a site write), its corners and its colour scale."""
    import numpy as np
    import rasterio
    from rasterio.warp import transform as to_lonlat
    with rasterio.open(path) as f:
        tags = {k[4:].lower(): v for k, v in f.tags().items() if k.startswith("ARE_")}
        left, bottom, right, top = f.bounds
        lons, lats = to_lonlat(f.crs, "EPSG:4326", [left, right, right, left], [top, top, bottom, bottom])
        arr = f.read(1)
    role = tags.get("role") or ("change" if path.name.startswith("change_") else "index")
    index = tags.get("index") or path.stem.rsplit("_", 1)[-1]
    lo, hi, stops = (-CHANGE_RANGE, CHANGE_RANGE, _CHANGE) if role == "change" else SCALES.get(index, (-1.0, 1.0, _VEG))
    v = arr[np.isfinite(arr)]
    return {"role": role, "index": index, "scene": tags.get("scene"), "datetime": tags.get("datetime"),
            # MapLibre's image source: top-left, top-right, bottom-right, bottom-left as [lon, lat]
            "corners": [[round(x, 7), round(y, 7)] for x, y in zip(lons, lats, strict=True)],
            "width": int(arr.shape[1]), "height": int(arr.shape[0]),
            "mean": round(float(v.mean()), 4) if v.size else None, "clear": round(float(v.size / arr.size), 3) if arr.size else 0,
            "legend": {"min": lo, "max": hi, "stops": stops}}


def render_png(path: Path) -> bytes:
    """The raster coloured on its fixed scale, masked pixels transparent."""
    import numpy as np
    import rasterio
    from PIL import Image
    meta = describe(path)
    lo, hi, stops = meta["legend"]["min"], meta["legend"]["max"], meta["legend"]["stops"]
    with rasterio.open(path) as f:
        arr = f.read(1).astype("float32")
    ok = np.isfinite(arr)
    t = np.clip((np.where(ok, arr, lo) - lo) / (hi - lo), 0, 1)
    xs = np.linspace(0, 1, len(stops))
    rgba = np.zeros((*arr.shape, 4), dtype="uint8")
    for c in range(3):
        rgba[..., c] = np.interp(t, xs, [_rgb(s)[c] for s in stops]).astype("uint8")
    rgba[..., 3] = np.where(ok, 255, 0)
    buf = io.BytesIO()
    Image.fromarray(rgba, "RGBA").save(buf, format="PNG")
    return buf.getvalue()
