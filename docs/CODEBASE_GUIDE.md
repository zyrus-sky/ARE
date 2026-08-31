# ARE (Agentic Research Engine) — Complete Codebase Guide & Technical Manual

> **Purpose of this document:**  
> This is the canonical technical reference manual for the ARE codebase. It provides an exhaustive, file-by-file map of the entire repository, documents the exact status of every feature (what is fully working, what is mocked/stubbed, and what is on the backlog), outlines system data-flow and UI layout, and gives step-by-step instructions for human engineers and AI coding agents on how to safely update and extend each subsystem.

---

## 1. Executive Summary & Architectural Philosophy

### 1.1 What ARE Is
ARE is a **spatial, agentic research workspace**: an infinite canvas where dropped-in research material (datasets, documents, audio, images) is automatically embedded and positioned by semantic similarity. The spatial proximity on the canvas is not decorative—it is a substantive finding.

Key differentiators:
1. **Layout as Analysis:** Cosine-similarity-driven clustering (via LanceDB vectors and UMAP/PCA 2D projection) is active by default, but toggleable globally and per-drop.
2. **Human-in-the-Loop Agentic Core:** An AI orchestrator (built on LangGraph) generates multi-step plans, executes sandboxed code, and proposes modified R/Python scripts. **Any modified script is rendered as a visual diff card and strictly requires explicit human sign-off before sandbox execution.** Code is never run unsandboxed on the host machine.
3. **Sector-Agnostic Core with Plugin Specialization:** The core canvas and agent engine know nothing about specific scientific domains. All domain behavior—tools, panels, external connectors (NASA, ISRO), reference knowledge banks, and report templates—is bundled into pluggable manifests (`plugin.json`).

### 1.2 Non-Negotiable Safety Guardrails (`AGENTS.md`)
Before modifying any code, both human developers and AI agents must obey:
- **Sandbox Boundary (`services/sandbox/`):** Never modify E2B session configurations, resource limits, or timeout values without explicit human approval.
- **Plugin Capability Boundary (`packages/plugin-sdk/`):** Never modify capability grants or default permissions without approval.
- **Zero Host Leak:** Agent-written code must run inside ephemeral, isolated sandboxes with scrubbed environment variables and no unauthorized host filesystem writes.
- **R Runtime Constraint:** R does not compile to WebAssembly. R code execution must always route to the isolated sandbox tier (Firecracker/E2B or sandboxed local subprocess), never through browser Wasm.

---

## 2. Complete File-by-File Codebase Catalog

```
D:\Projects_Grouped\ARE\
├── AGENTS.md                          # Mandatory agent rules, safety guardrails & constraints
├── GUARDRAILS.md                      # Codebase integrity rules & build invariant tests
├── README.md                          # Repository quickstart & high-level architecture overview
├── LICENSE                            # Apache 2.0 open-source license
├── pnpm-workspace.yaml                # Monorepo package workspace configuration
├── run.ps1                            # Windows PowerShell startup script (FastAPI + Vite)
├── run.sh                             # Unix bash startup script
├── presentation.html                  # 21-slide editorial interactive presentation deck
├── generate_pptx.py                   # Python script converting presentation to ARE_Presentation.pptx
├── ARE_Presentation.pptx              # Generated PowerPoint presentation
│
├── apps/
│   ├── canvas-engine/                 # Rust + wgpu infinite canvas engine (compiled to Wasm)
│   │   ├── Cargo.toml                 # Dependencies: wgpu, wasm-bindgen, web-sys, glam, serde
│   │   └── src/
│   │       ├── lib.rs                 # wasm-bindgen exports, canvas state lifecycle, JS bridge
│   │       ├── camera.rs              # 2D world-to-screen matrix, zoom (0.05x-10x), pan offset
│   │       ├── input.rs               # Mouse, drag, wheel, pointer capture event handler
│   │       ├── render/
│   │       │   ├── mod.rs             # Renderer abstraction, WebGPU/WebGL2 feature detection, Canvas2D pipeline
│   │       │   ├── pipeline.rs        # wgpu render pipeline stub & shader bindings for Phase 8
│   │       │   ├── node_renderer.rs   # GPU instanced node quad drawing logic
│   │       │   └── edge_renderer.rs   # Curved Bezier similarity edge rendering logic
│   │       ├── layout/
│   │       │   ├── mod.rs             # Layout module exports
│   │       │   ├── quadtree.rs        # Spatial index quadtree for viewport culling & hit testing
│   │       │   └── lod.rs             # Level-of-Detail manager (simplifies node geometry when zoomed out)
│   │       └── nodes/
│   │           ├── mod.rs             # CanvasNode data structure, NodeType enum, selection state
│   │           └── dataset_node.rs    # Dataset node specific metadata & category icon resolvers
│   │
│   └── desktop/                       # React 19 + TypeScript + Tailwind CSS desktop frontend
│       ├── package.json               # Frontend dependencies: React 19, Tailwind 4, Vite 6
│       ├── vite.config.ts             # Vite configuration with React and Tailwind plugins
│       ├── tsconfig.json              # TypeScript root configuration
│       ├── tsconfig.app.json          # TypeScript app-level compiler options
│       ├── index.html                 # Main application HTML entry point
│       └── src/
│           ├── main.tsx               # React root render entry
│           ├── index.css              # Global styles, Tailwind directives, dark theme tokens
│           ├── App.tsx                # Main application layout, sidebar state, modal management
│           └── components/
│               ├── canvas-host/
│               │   └── CanvasHost.tsx # High-performance hardware-accelerated infinite canvas component
│               └── panels/
│                   ├── LeftPanel.tsx       # Sector tool selector, similarity toggle & file drop palette
│                   ├── RightPanel.tsx      # Node inspector, data preview, simulation controls & report generator
│                   ├── AgentConsole.tsx    # Collapsible bottom agent log, goal input & Diff Approval Card
│                   └── TelemetryDrawer.tsx # OpenTelemetry diagnostics drawer showing real-time latencies
│
├── services/                          # Python backend services
│   ├── orchestrator/                  # LangGraph multi-step research agent
│   │   ├── api.py                     # FastAPI REST server exposing goal submission & diff approval
│   │   ├── graph/
│   │   │   └── engine.py              # LangGraph StateGraph (planner, diff_evaluator, sandbox_executor, visualizer)
│   │   ├── tools/
│   │   │   └── __init__.py            # Tool execution registry (descriptive stats, EIA generator, QDA coding)
│   │   └── checkpoints/
│   │       └── audit_trail.py         # Step-by-step state snapshot serialization & replay audit log
│   │
│   ├── embeddings/                    # Vector embedding & dimensionality reduction service
│   │   ├── embed.py                   # Semantic text extraction & 384-d normalized dense vector generator
│   │   ├── store.py                   # Embedded LanceDB vector store with namespace scoping & cosine search
│   │   ├── project.py                 # UMAP & PCA 2D dimensionality reduction & similarity edge generator
│   │   └── toggle.py                  # Global & per-drop similarity toggle manager (§4A.1)
│   │
│   ├── sandbox/                       # Isolated code execution boundary (Task 3.1)
│   │   ├── sessions.py                # IsolatedSandboxSession: ephemeral dir, env stripping, filesystem write barrier
│   │   └── tools/
│   │       └── descriptive_stats.py   # Sandboxed CSV statistical analysis tool (mean, std, IQR, correlations)
│   │
│   ├── reports/                       # Report synthesis service (Phase 6)
│   │   ├── render.py                  # Sandboxed Jinja2 template renderer
│   │   ├── citation_tracker.py        # Provenance citation tracker mapping sections to canvas source nodes
│   │   └── exporters/
│   │       └── markdown_export.py     # Clean Markdown and HTML document export generator
│   │
│   └── transcription/                 # Qualitative data analysis & audio transcription
│       └── model.py                   # Sources, Codes, Codebook, Memos data model with section-level text spans
│
├── plugins/                           # Installed domain plugins
│   ├── eia-environmental/             # Environmental Impact Assessment sector plugin
│   │   ├── plugin.json                # Manifest v2: tools, knowledge bank, report templates, permissions
│   │   ├── agent_tools.py             # Change detection & satellite telemetry simulation tools
│   │   ├── knowledge_bank/
│   │   │   └── index.csv              # Domain literature & reference datasets for auto-clustering
│   │   └── report_templates/
│   │       └── eia_summary.md.j2      # Jinja2 template for Environmental Impact Reports
│   │
│   └── example-biotech/               # Biotechnology / genomics example plugin
│       ├── plugin.json                # Manifest v2: molecule viewer node type, mutation analysis tool
│       ├── agent_tools.py             # Protein mutation analysis & structure prediction backend tools
│       ├── knowledge_bank/
│       │   └── index.csv              # UniProt & PDB benchmark reference index
│       └── report_templates/
│           └── findings_report.md.j2  # Biotech findings synthesis report template
│
├── packages/                          # Shared libraries and packages
│   ├── plugin-sdk/                    # Plugin authoring SDK and validation tools
│   │   ├── README.md                  # Plugin development guide & schema documentation
│   │   └── validator.py               # Strict JSON schema validator for plugin.json manifests (v1 & v2)
│   └── types/                         # Shared TypeScript interface definitions
│       ├── package.json               # Package configuration (@are/types)
│       └── src/
│           └── index.ts               # Core CanvasNode, Edge, PluginManifest, AgentGoal TS definitions
│
├── telemetry/                         # Observability & diagnostic tracing
│   ├── README.md                      # Telemetry instrumentation standards
│   └── tracer.py                      # OpenTelemetry Span wrapper recording subsystem latencies & memory
│
├── tests/                             # Comprehensive automated test suite (19/19 passing)
│   ├── e2e/
│   │   └── test_full_core_loop.py     # End-to-end integration test of the complete research lifecycle
│   ├── plugin-schema/
│   │   └── test_plugin_validation.py  # Schema enforcement tests for plugin manifests and CSV indexes
│   ├── sandbox-security/
│   │   └── test_sandbox_isolation.py  # Host filesystem quarantine, env scrubbing & timeout attack tests
│   ├── test_agent_orchestrator.py     # Multi-step planning, diff gate & checkpoint replay tests
│   ├── test_embeddings_service.py     # Vector generation, LanceDB search, UMAP projection & toggle tests
│   └── test_qualitative_qda.py        # QDA Codebook, text span tagging & research memo attachment tests
│
└── docs/                              # Project documentation & architectural blueprints
    ├── ARE_architecture.md            # Canonical architecture specification v2 (referenced by AGENTS.md)
    ├── ARE_architecture_v2.md         # Source of truth specification
    ├── ARE_build_tasklist.md          # 10-Phase chronological task list & progress log
    ├── DECISIONS.md                   # Formal Architecture Decision Records (ADRs 001 through 005)
    ├── CODEBASE_GUIDE.md              # THIS DOCUMENT — Complete technical manual & guide
    └── references/                    # Architectural reference repositories and canvas tutorial notes
```

---

## 3. Feature Status Matrix: Working vs. Mocked vs. Planned

| Subsystem / Feature | Status | Actual Implementation Details | How to Promote to Full Production |
|---|---|---|---|
| **Infinite Canvas Interaction** (Pan, Zoom, Drag-Drop, Selection) | **WORKING** | `CanvasHost.tsx` implements high-precision 60/120fps camera transformations with `devicePixelRatio` scaling, smooth zoom clamping (0.1x–4.0x), node drag-and-drop, and selection highlighting. | Production ready. Optional: bind directly to compiled Wasm canvas engine. |
| **Canvas Rendering Backend** | **MOCKED / DUAL** | `CanvasHost.tsx` uses high-performance HTML5 Canvas2D mirroring the Rust engine. The Rust engine (`apps/canvas-engine`) compiles to `wasm32-unknown-unknown` and has full WebGPU detection + Canvas2D fallback. Shaders in `pipeline.rs` are stubs. | Complete the WGSL instanced quad shaders in `apps/canvas-engine/src/render/pipeline.rs` and mount via `wasm-pack`. |
| **Embedding Generation** | **WORKING / DUAL** | `services/embeddings/embed.py` uses `sentence-transformers` (`all-MiniLM-L6-v2`) when PyTorch is available. If offline or `ARE_OFFLINE_EMBEDDINGS="1"`, uses deterministic sha256 token hashing into 384-d normalized vectors (ADR-004). | Provide network access or pre-download HuggingFace model cache to activate local neural embeddings. |
| **Vector Database & Similarity Search** | **WORKING** | `services/embeddings/store.py` reads and writes to local embedded LanceDB (`lancedb`), indexing embeddings under isolated namespaces with cosine similarity search. | Production ready. Scales to millions of local vectors. |
| **2D Spatial Projection & Edge Formation** | **WORKING** | `services/embeddings/project.py` projects high-dim vectors to 2D canvas coordinates using UMAP (`umap-learn`) with PCA fallback. Forms pairwise similarity edges above configurable threshold (default 0.70). | Production ready. |
| **Edge Explanation Tooltips** | **WORKING** | `_extract_contributing_terms()` in `project.py` analyzes overlapping vocabulary between connected nodes to display top explanatory terms (e.g. `ndvi_index`, `canopy`) on edge hover. | Production ready. Can be augmented with LLM edge summarization. |
| **Similarity Toggle (§4A.1)** | **WORKING** | `services/embeddings/toggle.py` enforces global ON/OFF session state and per-drop skip override. Skipped nodes receive dashed borders and "NOT ANALYZED" badges, and can be embedded later on demand. | Production ready. Tested in unit and e2e test suites. |
| **LangGraph Agent Orchestrator** | **WORKING** | `services/orchestrator/graph/engine.py` runs a 4-node state machine: `planner` $\to$ `diff_evaluator` $\to$ `sandbox_executor` $\to$ `canvas_visualizer`. Emits visual step nodes to canvas. | Production ready. Connect OpenAI/Anthropic/Gemini API key in environment to switch from rule-based planner to full LLM. |
| **Human-in-the-Loop Diff Gate** | **WORKING** | When a modified script is required, execution halts at `diff_evaluator`. A unified diff is generated and sent to `AgentConsole.tsx` and `CanvasHost.tsx`. The sandbox refuses to run without human approval. | Production ready. Strictly verified by automated test `test_agent_script_modification_diff_approval_barrier`. |
| **Execution Sandbox (Local)** | **WORKING** | `services/sandbox/sessions.py` executes code in ephemeral temp directories, strips sensitive environment variables (`AWS_*`, `OPENAI_*`, etc.), and monkeypatches Python's `open()` to block unauthorized host writes. | Production ready for local evaluation. |
| **Execution Sandbox (Cloud E2B)** | **STUBBED** | The architecture is designed to dispatch to E2B Firecracker microVMs (`@e2b/code-interpreter`). The local runner simulates this boundary via sanitized sub-processes. | Add E2B API key and instantiate `e2b.Sandbox.create()` in `sessions.py` for cloud microVM execution. |
| **R Script Execution** | **WORKING / CONDITIONAL** | `sessions.py` detects `Rscript` on system PATH. If installed, executes with `--vanilla`. If missing (common on developer devboxes), returns exit code 127 with diagnostic message without crashing. | Install R runtime on host machine or route R scripts to remote E2B microVM. |
| **Report Synthesis & Citation Tracker** | **WORKING** | `services/reports/render.py` populates Jinja2 templates from canvas state. `citation_tracker.py` audits every populated section and links it to source canvas nodes or knowledge bank entries. | Production ready. Supports Markdown and HTML export. |
| **Plugin System (v1 & v2 Manifests)** | **WORKING** | `packages/plugin-sdk/validator.py` strictly validates manifests including `ui_components`, `backend_tools`, `knowledge_bank`, and `report_templates`. Shipped with two functional plugins (`eia-environmental` and `example-biotech`). | Production ready. |
| **Qualitative QDA Coding** | **WORKING** | `services/transcription/model.py` provides Sources, Codes, Codebook, and Memos with section-level text span tagging and color-coded annotation retrieval. | Production ready. |
| **Audio Transcription / Diarization** | **MOCKED** | Audio node data structures and QDA models are complete. Live Whisper/pyannote models are stubbed with sample transcripts to avoid downloading multi-gigabyte models on dev setups. | Integrate `faster-whisper` and `pyannote.audio` pipeline in `services/transcription/`. |
| **Telemetry & Latency Diagnostics** | **WORKING** | `telemetry/tracer.py` records subsystem latencies and error rates. The in-app `TelemetryDrawer.tsx` visualizes live system health across canvas, agent, sandbox, and embedding services. | Production ready. Can be pointed to Jaeger or OTLP collector. |
| **Tauri Desktop Native Wrapper** | **PLANNED** | The app currently runs as a high-performance web app via Vite dev server (`http://localhost:1420`) and FastAPI (`http://localhost:8000`). `apps/desktop/src-tauri` is scaffolded for packaging. | Run `pnpm tauri dev` or `pnpm tauri build` once Tauri CLI is invoked. |

---

## 4. UI Layout & Application Architecture

The frontend layout follows Section 9 of the architecture specification:

```
┌────────────────────────────────────────────────────────────────────────────────────────┐
│  ARE Top Navigation Bar               [Toggle: Similarity ON/OFF]  [Telemetry: 12ms]   │
├─────────────────┬───────────────────────────────────────────────────┬──────────────────┤
│ LEFT PANEL      │ CENTER INFINITE CANVAS                            │ RIGHT PANEL      │
│                 │                                                   │                  │
│ • Sector Tools  │ • Pan: Middle-click or drag empty space           │ • Node Inspector │
│ • Active Plugin │ • Zoom: Mouse wheel (0.1x to 4.0x)                │ • Data Summary   │
│   Actions       │ • Nodes: Left-click to select, drag to reposition │ • Run Analysis   │
│ • Drop Palette: │ • Edge Tooltips: Hover similarity links           │ • Simulation     │
│   - CSV/Parquet │ • Visual Flow: Agent plan execution steps         │   Parameters     │
│   - Audio files │ • Diff Card: Human-in-the-loop review             │ • Report Preview │
│   - Image/PDF   │ • "NOT ANALYZED" badges on skipped drops          │   & Synthesis    │
│                 │                                                   │                  │
├─────────────────┴───────────────────────────────────────────────────┴──────────────────┤
│ BOTTOM AGENT CONSOLE (Collapsible)                                                     │
│ [Goal Input: "Analyze satellite reflectance and run dispersion model..."]  [Plan / Run] │
│ Logs: [PLANNER] Generated 3 steps  •  [SECURITY CHECKPOINT] Diff approved  •  ✓ Done    │
└────────────────────────────────────────────────────────────────────────────────────────┘
```

### Key Interactive Features:
1. **Interactive Canvas Navigation:** Hold Left Click or Middle Click on empty space to pan. Scroll mouse wheel to zoom centered at the cursor.
2. **Dynamic Drag-and-Drop:** Dragging any file onto the canvas creates a typed node at that coordinate. If Similarity is ON, the node is embedded and animated into proximity with its nearest neighbors.
3. **Diff Approval Modal & Card:** When the agent needs to modify an R or Python script, a high-contrast diff viewer appears in both the canvas and the bottom console with additions highlighted in emerald green and deletions in rose red.

---

## 5. Technology Stack & Prerequisites

### 5.1 System Requirements
- **Operating System:** Windows 10/11, macOS 12+, or modern Linux (Ubuntu 22.04+).
- **Python:** 3.11 or higher.
- **Node.js:** v20.x or higher with `npm` or `pnpm`.
- **Rust Toolchain:** 1.80+ with `wasm32-unknown-unknown` target.
- **Hardware Acceleration:** WebGL2 or WebGPU capable GPU (NVIDIA, AMD, Intel, or Apple Silicon).

### 5.2 Python Dependencies (`services/`)
- `fastapi`, `uvicorn` (REST API backend)
- `langgraph`, `langchain-core` (Agent orchestration)
- `lancedb`, `pyarrow` (Vector database)
- `sentence-transformers`, `torch` (Embeddings)
- `umap-learn`, `scikit-learn`, `scipy`, `numpy` (Dimensionality reduction)
- `jinja2` (Sandboxed report generation)
- `pytest` (Test suite)

### 5.3 Frontend Dependencies (`apps/desktop/`)
- `react` 19, `react-dom` 19
- `tailwindcss` 4, `@tailwindcss/vite`
- `vite` 6
- `typescript` 5.8+

---

## 6. How to Run the Project Locally

### 6.1 Running with One Command (PowerShell)
From the repository root on Windows:
```powershell
.\run.ps1
```
This automatically:
1. Cleans up any orphaned processes on ports `8000` and `1420`.
2. Starts the Python FastAPI Orchestrator backend at `http://127.0.0.1:8000`.
3. Starts the React Desktop Frontend at `http://localhost:1420`.
4. Opens interactive API documentation at `http://127.0.0.1:8000/docs`.

### 6.2 Running Manually

**Terminal 1 — Python Backend:**
```powershell
$env:PYTHONPATH="."
python -m uvicorn services.orchestrator.api:app --host 127.0.0.1 --port 8000 --reload
```

**Terminal 2 — React Desktop Frontend:**
```powershell
cd apps/desktop
npm install
npm run dev
```

**Terminal 3 — Running Tests:**
```powershell
$env:PYTHONPATH="."
$env:ARE_OFFLINE_EMBEDDINGS="1"
pytest -v
```

---

## 7. Developer & AI Maintenance Guide: How to Update Subsystems

### 7.1 How to Add a New Tool to the Agent
1. Open [`services/orchestrator/tools/__init__.py`](file:///d:/Projects_Grouped/ARE/services/orchestrator/tools/__init__.py).
2. Define your tool execution function:
   ```python
   def my_custom_tool(params: dict) -> str:
       # Implement logic or call isolated sandbox
       return json.dumps({"status": "success", "data": ...})
   ```
3. Register the tool in `TOOL_REGISTRY`:
   ```python
   TOOL_REGISTRY["my_custom_tool"] = my_custom_tool
   ```
4. Update the rule-based fallback planner in [`services/orchestrator/graph/engine.py`](file:///d:/Projects_Grouped/ARE/services/orchestrator/graph/engine.py) (`_fallback_plan`) and add the tool name to `available_tools` in the LLM prompt.

### 7.2 How to Create a New Sector Plugin
1. Create a new directory under `plugins/<plugin-id>/`.
2. Create `plugin.json` following the schema in `packages/plugin-sdk/validator.py`:
   ```json
   {
     "plugin_id": "my-domain-plugin",
     "name": "My Domain Research Plugin",
     "version": "1.0.0",
     "sector": "astrophysics",
     "ui_components": {
       "left_panel_tools": [
         { "id": "star_survey", "label": "Survey Stars", "icon": "sparkles" }
       ]
     },
     "backend_tools": [
       { "name": "spectral_analysis", "entry": "agent_tools.py:run_spectral", "sandbox_tier": "e2b" }
     ],
     "knowledge_bank": {
       "index": "knowledge_bank/index.csv",
       "embed_fields": ["title", "description", "tags"],
       "namespace": "astrophysics"
     },
     "report_templates": [
       {
         "id": "survey_summary",
         "label": "Survey Summary Report",
         "file": "report_templates/survey_summary.md.j2",
         "output_formats": ["md", "pdf"],
         "sections": ["executive_summary", "spectral_table", "citations"]
       }
     ],
     "permissions": {
       "network": ["api.sky-survey.org"],
       "filesystem": "sandbox-scoped-only"
     }
   }
   ```
3. Implement `agent_tools.py`, create `knowledge_bank/index.csv`, and write the Jinja2 template under `report_templates/`.
4. Run validation test to verify:
   ```powershell
   pytest tests/plugin-schema/test_plugin_validation.py
   ```

### 7.3 How to Switch Canvas from Canvas2D to WebGPU
1. Navigate to `apps/canvas-engine/`.
2. Open `src/render/pipeline.rs`.
3. Implement the WGSL vertex and fragment shaders for instanced node rendering.
4. Compile the Wasm module:
   ```powershell
   cargo build --target wasm32-unknown-unknown --release
   ```
5. In `apps/desktop/src/components/canvas-host/CanvasHost.tsx`, import the compiled Wasm initializer and bind the canvas element to `Renderer::new()`.

---

## 8. Summary of Verification Status

As of **September 2026**, the codebase is verified as follows:
- **Test Suite:** 19 out of 19 automated tests passing across E2E research loops, security isolation quarantine, schema validation, and LangGraph orchestration.
- **Frontend Build:** Clean TypeScript compilation with zero errors via `tsc -b && vite build`.
- **Rust Canvas Engine:** Successfully compiles to `wasm32-unknown-unknown` with all feature gates in place.
- **Documentation:** Canonical specification [`docs/ARE_architecture.md`](file:///d:/Projects_Grouped/ARE/docs/ARE_architecture.md) synchronized and all ADRs logged in [`docs/DECISIONS.md`](file:///d:/Projects_Grouped/ARE/docs/DECISIONS.md).
