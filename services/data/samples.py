"""Sample data shipped with the repository: imported on request as datasets tagged ``sample``.

These files are small illustrative tables (not real measurements); they exist so a new user can try every page.
"""

from __future__ import annotations

from pathlib import Path

from services.common.are_types import DatasetInfo
from services.data.catalog import Catalog
from services.data.ingest import import_file

_ROOT = Path(__file__).resolve().parents[2]
SAMPLES = [
    ("data/eia_deforestation_hotspots.csv", "Deforestation hotspots (sample)", "Illustrative forest-loss hotspots with coordinates."),
    ("data/stock_market_quant.csv", "Stock market time series (sample)", "Illustrative daily prices and volatility for a few assets."),
    ("data/social_media_misinformation.csv", "Social media posts (sample)", "Illustrative posts with engagement and misinformation labels."),
    ("tests/data/psychology_burnout_interviews.csv", "Burnout interviews (sample)", "Illustrative interview excerpts with burnout scores."),
]


def load_samples(catalog: Catalog) -> list[DatasetInfo]:
    """Import the sample files that are present and not yet in the catalog."""
    have = {d.source.path for d in catalog.list(tag="sample")}
    added: list[DatasetInfo] = []
    for rel, name, desc in SAMPLES:
        path = _ROOT / rel
        if path.is_file() and str(path) not in have:
            added += import_file(catalog, path, name=name, kind="sample", tags=["sample"],
                                 description=desc + " Shipped with ARE for trying things out; not real data.")
    return added
