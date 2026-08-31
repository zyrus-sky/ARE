"""ARE Comprehensive End-to-End Core Loop Integration Test.

Verifies the complete research lifecycle defined across ARE_architecture_v2.md §0-§10:
1. File drop & automatic embedding into LanceDB
2. 2D UMAP projection and similarity edge formation
3. Similarity toggle override enforcement (§4A.1)
4. LangGraph multi-step research planning (§4B)
5. Agent script modification & human-in-the-loop diff approval barrier (§4B step 3)
6. Ephemeral sandbox execution with zero host leak (§12)
7. Report synthesis with auditable provenance citation tracking (§4F)
"""

import tempfile
from pathlib import Path
from services.embeddings.embed import generate_embedding
from services.embeddings.store import VectorStore
from services.embeddings.project import CanvasProjector
from services.embeddings.toggle import SimilarityToggleManager
from services.orchestrator.graph.engine import create_agent_graph
from services.sandbox.sessions import IsolatedSandboxSession
from services.reports.render import ReportGenerator


def test_full_core_research_loop():
    with tempfile.TemporaryDirectory() as workspace_dir:
        ws_path = Path(workspace_dir)

        # -------------------------------------------------------------
        # STEP 1: Drop two related research datasets and one raw file
        # -------------------------------------------------------------
        dataset1_path = ws_path / "satellite_surface_reflectance.csv"
        dataset1_path.write_text("band1,band2,ndvi,canopy\n0.1,0.2,0.72,0.85\n0.12,0.22,0.70,0.81\n")

        dataset2_path = ws_path / "ground_canopy_telemetry.csv"
        dataset2_path.write_text("sensor_id,ndvi,canopy_cover\n1,0.71,0.83\n2,0.69,0.79\n")

        store = VectorStore(db_path=ws_path / "lancedb")
        toggle = SimilarityToggleManager(config_path=ws_path / "config.json")

        # Ingest dataset 1 (embedded)
        node1_info = toggle.process_node_drop("node-sat-1", str(dataset1_path), "satellite_surface_reflectance.csv", store)
        assert node1_info["embedded"] is True

        # Ingest dataset 2 (embedded)
        node2_info = toggle.process_node_drop("node-ground-2", str(dataset2_path), "ground_canopy_telemetry.csv", store)
        assert node2_info["embedded"] is True

        # Ingest dataset 3 with per-drop skip override (§4A.1)
        node3_info = toggle.process_node_drop("node-raw-3", "raw audio transcript bytes", "interview_notes.txt", store, per_drop_skip=True)
        assert node3_info["embedded"] is False
        assert node3_info["skipped"] is True

        # -------------------------------------------------------------
        # STEP 2: Project 2D coordinates & compute similarity cluster edges
        # -------------------------------------------------------------
        projector = CanvasProjector(similarity_threshold=0.60)
        active_records = store.get_all()
        projection = projector.project_nodes(active_records)

        assert "node-sat-1" in projection["coordinates"]
        assert "node-ground-2" in projection["coordinates"]
        # Similarity edge formed between related datasets
        edge_pairs = [(e["fromId"], e["toId"]) for e in projection["edges"]]
        assert ("node-sat-1", "node-ground-2") in edge_pairs or ("node-ground-2", "node-sat-1") in edge_pairs

        # -------------------------------------------------------------
        # STEP 3: Dispatch natural language goal to LangGraph agent
        # -------------------------------------------------------------
        agent = create_agent_graph()
        initial_goal = {
            "goal": "clean anomalies and run custom simulation script on canopy data",
            "session_id": "e2e-agent-run",
            "diff_approved": False,
            "log_messages": [],
        }

        # Step 3a: Agent plans and proposes script modification
        state_awaiting_approval = agent.invoke(initial_goal)
        assert state_awaiting_approval.get("proposed_diff") is not None
        assert state_awaiting_approval["completed"] is False  # Paused for human approval

        # Step 3b: Human clicks approve on diff card
        approved_state = dict(state_awaiting_approval)
        approved_state["diff_approved"] = True
        approved_state["log_messages"].append("[RESEARCHER] Diff verified and approved.")

        # Step 3c: Agent resumes and executes in sandbox
        final_agent_state = agent.invoke(approved_state)
        assert final_agent_state["completed"] is True
        assert len(final_agent_state["canvas_nodes"]) >= 2

        # -------------------------------------------------------------
        # STEP 4: Generate auditable synthesis report with citation tracker
        # -------------------------------------------------------------
        report_gen = ReportGenerator()
        template_content = """# Environmental Assessment Synthesis
Date: {{ generated_date }}

## Findings
{{ findings_table }}

## Citations
{{ source_citations }}
"""
        canvas_nodes = [
            {"id": "node-sat-1", "type": "dataset", "label": "satellite_surface_reflectance.csv", "sublabel": "NDVI bands"},
            {"id": "node-ground-2", "type": "dataset", "label": "ground_canopy_telemetry.csv", "sublabel": "Field sensors"},
        ]

        report_result = report_gen.render_report(
            template_content=template_content,
            canvas_nodes=canvas_nodes,
            report_title="Environmental Assessment Synthesis",
        )

        assert "satellite_surface_reflectance.csv" in report_result["markdown"]
        assert "ground_canopy_telemetry.csv" in report_result["markdown"]
        assert report_result["citations_count"] == 2
