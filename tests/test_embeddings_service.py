"""Unit tests for Phase 2 — Embedding & Similarity Layer.

Verifies:
- Task 2.1: Dataset text extraction & vector generation
- Task 2.2: LanceDB / VectorStore persistence & nearest-neighbor search
- Task 2.3 & 2.5: 2D projection, similarity edge threshold, and contributing terms
- Task 2.4: Global & per-drop similarity toggle behaviors
"""

import tempfile
from pathlib import Path
from services.embeddings.embed import generate_embedding, extract_dataset_summary
from services.embeddings.store import VectorStore
from services.embeddings.project import CanvasProjector
from services.embeddings.toggle import SimilarityToggleManager


def test_embed_csv_and_text():
    with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False) as f:
        f.write("species,canopy_height,ndvi,moisture\nOak,24.5,0.78,0.42\nPine,18.2,0.65,0.38\nMaple,21.0,0.72,0.40\n")
        csv_path = f.name

    try:
        vec, summary = generate_embedding(csv_path)
        assert len(vec) == 384
        assert "canopy_height" in summary
        assert "ndvi" in summary
        # Verify L2 normalization
        norm = sum(x * x for x in vec) ** 0.5
        assert abs(norm - 1.0) < 1e-3
    finally:
        Path(csv_path).unlink(missing_ok=True)


def test_vector_store_persistence_and_search():
    with tempfile.TemporaryDirectory() as tmpdir:
        store = VectorStore(db_path=tmpdir)

        # Add 3 test vectors
        store.add_node_vector("node-env-1", [0.5] * 384, "forestry_2026.csv", "canopy coverage and ndvi", namespace="workspace")
        store.add_node_vector("node-env-2", [0.48] * 384, "sensor_readings.csv", "soil moisture and canopy data", namespace="workspace")
        store.add_node_vector("node-fin-1", [-0.5] * 384, "q3_financials.csv", "quarterly revenue and operating margins", namespace="workspace")

        # Search for environmental query
        results = store.search_similarity([0.5] * 384, limit=2)
        assert len(results) == 2
        assert results[0]["id"] == "node-env-1"
        assert results[0]["similarity"] > 0.99
        assert results[1]["id"] == "node-env-2"
        assert results[1]["similarity"] > 0.90


def test_canvas_projector_and_edge_explainers():
    projector = CanvasProjector(similarity_threshold=0.65)
    nodes = [
        {
            "id": "node-1",
            "vector": [0.8, 0.2] + [0.0] * 382,
            "label": "satellite_deforestation.csv",
            "text_summary": "Amazon basin satellite imagery canopy loss and deforestation index",
        },
        {
            "id": "node-2",
            "vector": [0.78, 0.22] + [0.0] * 382,
            "label": "forest_ranger_reports.csv",
            "text_summary": "Field reports on illegal logging canopy loss and deforestation activity",
        },
        {
            "id": "node-3",
            "vector": [-0.8, -0.2] + [0.0] * 382,
            "label": "stock_market_trends.csv",
            "text_summary": "Daily equity volatility index and tech sector market returns",
        },
    ]

    result = projector.project_nodes(nodes)
    coords = result["coordinates"]
    edges = result["edges"]

    assert "node-1" in coords
    assert "node-2" in coords
    assert "node-3" in coords

    # node-1 and node-2 should have a high similarity edge
    edge_pairs = [(e["fromId"], e["toId"]) for e in edges]
    assert ("node-1", "node-2") in edge_pairs or ("node-2", "node-1") in edge_pairs

    # Verify edge has contributing term explainers (Task 2.5)
    target_edge = next(e for e in edges if (e["fromId"], e["toId"]) in [("node-1", "node-2"), ("node-2", "node-1")])
    assert len(target_edge["contributingTerms"]) > 0
    assert any("deforestation" in t or "canopy" in t for t in target_edge["contributingTerms"])


def test_similarity_toggle_and_skip_override():
    with tempfile.TemporaryDirectory() as tmpdir:
        cfg_file = Path(tmpdir) / "config.json"
        toggle = SimilarityToggleManager(config_path=cfg_file)
        store = VectorStore(db_path=tmpdir)

        # 1. Global ON + no override -> Embedded
        res1 = toggle.process_node_drop("n1", "sample content 1", "sample1.txt", store, per_drop_skip=False)
        assert res1["embedded"] is True
        assert res1["skipped"] is False

        # 2. Global ON + per_drop_skip -> Skipped (§4A.1)
        res2 = toggle.process_node_drop("n2", "sample sensitive content", "sensitive.csv", store, per_drop_skip=True)
        assert res2["embedded"] is False
        assert res2["skipped"] is True

        # 3. Global OFF -> Skipped
        toggle.set_global_toggle(False)
        res3 = toggle.process_node_drop("n3", "sample content 3", "sample3.txt", store, per_drop_skip=False)
        assert res3["embedded"] is False
        assert res3["skipped"] is True

        # 4. Manual on-demand embed later (§4A.1 step 4)
        res4 = toggle.manual_embed_node("n2", "sample sensitive content", "sensitive.csv", store)
        assert res4["embedded"] is True
        assert res4["skipped"] is False
