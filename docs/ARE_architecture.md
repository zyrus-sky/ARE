# ARE — Agentic Research Engine
## Architecture, Tech Stack, Reference Code & Data-Flow Pipeline
### v2 — updated with extended plugin manifest (knowledge bank + report templates), similarity-toggle spec, and canvas-engine clarification
### v3 direction (2026-09-30) — paper-to-block engine + research objects; see §0.1 and `implementation_plan.md`

---

## 0. The Whole Idea (Concept Overview)

**ARE is a spatial, agentic workspace for research** — an infinite canvas where a researcher drops in raw material (datasets, documents, audio, images) the way they'd drop an image into Figma, and the canvas itself becomes the analysis environment rather than just a display for finished charts.

**Core mechanic:** every piece of dropped-in data gets embedded and positioned on the canvas by semantic similarity — datasets that are conceptually related cluster near each other automatically (cosine-similarity-driven layout), so spatial proximity on the canvas *means something* rather than being arbitrary. This is the thing that makes ARE not just "a whiteboard" — the layout itself is a finding. **This behavior is on by default and must be toggleable** — globally (a session-level switch in settings) and per-drop (an option in the drop/import dialog to skip embedding for a given file) — for cases where a researcher wants to place raw material without triggering analysis, or is working with sensitive material they don't want vectorized yet. See Section 4A.1 for the toggle spec.

**Agentic core:** rather than the researcher manually running each analysis step, an agent can combine existing tools (including R/Python scripts) to carry out multi-step analysis — and where no existing tool fits, the agent can propose a *modified* script, shown as a diff for approval before it ever runs (in an isolated sandbox, never on the host machine). This is the "intelligent action taker" piece — it's meant to save the hours a researcher spends manually chaining together cleaning → transform → analyze → visualize steps.

**Sector-agnostic by design, sector-specific by plugin:** the core canvas/embedding/agent engine doesn't know or care what field it's being used for. Left/right panels, specialized tools, external data connectors (NASA, ISRO, sector APIs), reference knowledge banks, and report templates are all delivered as plugins — a `.zip` with a manifest and backend logic — so the same core product serves an environmental scientist, a psychologist, and a business analyst without forking the codebase. See Section 4E and Section 6 for the full extended manifest schema.

**Built-in research capabilities beyond generic canvas tools:**
- Audio → transcription → speaker diarization → LLM-assisted thematic coding (open/axial/selective), for psych/social/business qualitative research — modeled on real QDA practice (sources, codes, codebook, memos), not just "AI summarize this."
- Simulation/modeling support for domains like environmental impact assessment, pulling from live sector databases (satellite/remote-sensing data, etc.) and running simulation scripts in the same sandboxed agent pipeline.
- All of this stays on the same canvas as the raw data it came from — a transcript's themes, a dataset's embedding cluster, and a simulation's output are all nodes in the same spatial graph, linked back to their sources.
- **Plugin-supplied reference data and auto-generated reports** — a plugin can ship its own curated dataset index (the "knowledge bank") and report templates, so a sector plugin doesn't just add buttons, it adds domain knowledge and a way to turn canvas findings into a shareable document. See Section 4F.

**What it deliberately is not:** a BI dashboard tool (see Section 11 for the Tableau comparison), a general-purpose whiteboard, or a chatbot with file upload. It's closest in spirit to Obsidian Canvas / Scrintal (spatial, local-first, your-data-your-machine) crossed with a qualitative-research tool crossed with an agentic data-science assistant — but no single existing product combines all three, which is the actual opportunity here.

### 0.1 v3 direction: papers become blocks, the canvas holds research objects

Adopted 2026-09-30 (DECISION-006). Full plan, phases and open decisions: `implementation_plan.md`.

- **Why:** a node-graph analysis tool is already well served by KNIME, and competing on generic nodes is a losing position. What no incumbent does is turn *published methods* into tools a domain researcher can run.
- **Core — Paper-to-Block Engine.** A user drops an arXiv link, DOI, PDF, GitHub repo or Hugging Face model. ARE resolves the paper, code (pinned to a commit), weights and licences into a **Readiness Report** (S1), extracts a **Method Card** whose every field is backed by a verified quote (S2), builds it in a sandbox (S3), wraps it as a typed block (S4), verifies it against the paper (S5, trust levels Reproduced / Example / Smoke / Reimplemented) and registers it for reuse (S6). S1–S2 are implemented in `services/intake/`; S3+ are planned.
- **Research Objects layer (Foundry-style).** The main surface shows the *things* being studied (sites on a globe, facilities, organizations, products, scans, proteins). Blocks whose input types fit an object appear as actions on it; results come back as properties or linked objects, each with provenance.
- **What changes from v2:** the similarity-driven layout of §0 stays, but as one *lens* (view) rather than the core mechanic. The node pipeline editor becomes "view source" for a question. Plugins (§6) keep working; manifest v3 adds a `block` kind (§6.1).

---

## 1. Recommended Tech Stack

| Layer | Technology | Why |
|---|---|---|
| Canvas rendering | **Rust → WebAssembly + WebGPU** (fallback WebGL2) | Near-native perf, no GC pauses, matches Figma/Modyfi's proven architecture |
| Canvas base (fork, don't rebuild) | **tldraw** (renders shapes as DOM/CSS elements over canvas, not pure GPU drawing; MIT-licensed starter kits, production use needs a license key) *or* **rnote/wcanvas/infinite-canvas-tutorial** (Rust+wgpu, fully open-source, no licensing cost) | Don't build shape-editing, panning, selection, snapping from zero — **but see tradeoff below, and see 1.1 on why this is a "build equivalent," not "extract Figma"** |
| Surrounding UI (panels, forms, sector buttons) | **React + TypeScript + Tailwind** | Matches Figma's own split; fast iteration, huge component ecosystem |
| Desktop wrapper | **Tauri (Rust core)** over Electron | 10–20MB vs 150MB+, native sandboxing, spawns your Python backend as a sidecar process |
| Backend / agent orchestration | **Python + LangGraph** (or CrewAI if you want role-based agents faster) | LangGraph = explicit stateful graph, checkpointing, audit trail — important since agents will modify/run R code |
| LLM(s) | **Gemma / local model for privacy-sensitive research, or hosted Claude/GPT via API for heavier reasoning** | Hybrid: local for on-device transcription/coding tasks, cloud for complex multi-step reasoning if user opts in |
| Code execution (R/Python, agent-modifiable) | **E2B (Firecracker microVM sandbox)** — self-hosted for full data control, or **Docker+gVisor** if fully offline | This is your highest-risk subsystem; never run agent-written code as a bare subprocess |
| Embeddings / vector search | **sentence-transformers or Gemma-embeddings locally**, stored in **LanceDB** (embeddable, no server needed for local-first mode; see 7.5) | LanceDB is file-based and Rust-native — pairs naturally with a Tauri/Rust backend |
| Dimensionality reduction for canvas layout | **UMAP** (Python) or **umap-js** (client-side, for smaller sets) | Standard approach for projecting embeddings into 2D canvas coordinates while preserving cosine relationships |
| Audio transcription | **Whisper / faster-whisper** + **pyannote** for speaker diarization | De-facto open-source standard; pairs well with LLM-based thematic coding pass afterward |
| Plugin system | **JSON-blueprint manifest + sandboxed backend script + knowledge-bank index + report templates**, dynamic React component factory | Keeps frontend safe (no injected JS) — validated pattern used by CMS/no-code tools like Retool/Plasmic; extended in Section 6 |
| Sector datasets | **NASA Earthdata API / GIBS**, **ISRO Bhuvan API**, **api.nasa.gov**, sector-specific REST wrappers per plugin | All have open, documented APIs; wrap each as a plugin "data connector" tool |

### 1.1 Clarification: why you can't fork Figma's actual engine — and what "matching it" really means

Worth stating plainly so the plan doesn't get built on a wrong assumption: **Figma's rendering engine cannot be crawled, extracted, or reused.** It's closed-source, shipped only as compiled/obfuscated C++→Wasm inside their app, with no public source — there is nothing to extract, and attempting to would violate their terms of service regardless. This isn't a "hard but possible" option; it's simply not available as a component.

What this document actually recommends instead — and what gets you the *result* you want (Figma-grade infinite-canvas performance) — is studying Figma's publicly-known architecture (C++→Wasm→WebGPU/GPU-drawn nodes rather than DOM elements) and building an equivalent using **open-source projects that already implement that same class of pipeline**: `xiaoiver/infinite-canvas-tutorial` (a reference that explicitly compares Figma's, Modyfi's, and others' rendering pipelines), plus forkable starting points like `neo-space` and `wcanvas` (both Rust+wgpu). This is the intent behind the "Rust→Wasm+WebGPU" row above — it is a from-the-ground-up build using proven patterns, not a code transplant.

The one alternative that *does* give you pre-built editing primitives is `tldraw` — but it renders shapes as DOM/CSS elements, which is a real tradeoff, not a shortcut to Figma's engine either. See the tradeoff note below.

**A note on the canvas-base tradeoff (DOM vs. GPU rendering):** tldraw is fast to build on because it gives you shape editing, selection, and snapping for free — but it positions shapes as actual HTML/CSS elements over the canvas, not pure WebGL/WebGPU drawing. That's fine for a whiteboard with hundreds of shapes, but ARE's embedding-driven node clouds (potentially thousands of dataset nodes, repositioned live as UMAP layouts update) will hit DOM reflow/layout-thrashing costs at that scale — the same class of problem Figma avoided by moving its canvas to C++→Wasm→WebGPU instead of DOM. The Rust+wgpu options (`neo-space`, `wcanvas`, `infinite-canvas-tutorial`) are the better *technical* fit for that specific feature and are fully open-source (OSS) with no licensing cost, but you give up tldraw's built-in editing primitives and have to build them yourself. If the embedding-node-cloud view is core to ARE's value (it sounds like it is), that pushes toward the Rust+wgpu path despite the higher build cost — possibly using tldraw-style DOM rendering only for lighter UI chrome, not the dense data-node layer.

---

## 2. Real GitHub Projects You Can Build On

**Canvas engines (fork or study):**
- `tldraw/tldraw` — production-grade infinite canvas SDK (React). MIT for dev; **production use needs a license key** — check tldraw.dev before shipping commercially. Fastest path to a working canvas.
- `xiaoiver/infinite-canvas-tutorial` — excellent open reference explicitly comparing how Figma (C++→Wasm+WebGL/WebGPU), Modyfi (Rust wgpu→Wasm), and others render infinite canvases. Best single resource for understanding the *actual* rendering pipeline choices, and the closest legitimate substitute for "study Figma's engine."
- `light-magician/neo-space` and `light-magician/infinite-canvas-webgl` — Rust+Wasm infinite canvas projects, plugin-friendly, closer to your "no corporate middleman" / full-control goal than tldraw.
- `tspython/wcanvas` — Excalidraw-style canvas built directly on `wgpu-rs` (WebGPU), good minimal reference for the rendering core.
- `tldraw/workflow-template` — **directly relevant**: a starter kit for node/port-based drag-and-drop workflow builders on tldraw. Very close to your "agent flow visualization" and plugin-node concept.

**Embedding visualization (closest existing analog to your cosine-relation canvas):**
- `cmudig/emblaze` — interactive embedding-space comparison tool, WebGL scatter (PixiJS) + Python backend. Directly demonstrates dataset-embedding-to-canvas rendering at scale; worth reading its rendering code even if you don't reuse it directly.
- `lmcinnes/umap` — the reference UMAP implementation for projecting embeddings to 2D for canvas placement.

**Agent orchestration:**
- `langchain-ai/langgraph` — stateful graph-based agent framework; best fit for your "combinatorial tool use + audit trail + modifiable R tools" requirement.
- `crewAIInc/crewai` — faster to prototype with if you want role-based agents (e.g., "Transcriber agent," "Statistician agent," "Simulation agent") rather than a single graph.

**Sandboxed code execution:**
- `e2b-dev/E2B` — open-source (Apache 2.0) SDK, Firecracker-microVM sandboxes, **supports R directly** via `runCode(..., {language: 'r'})`. Self-hostable if you need full data residency for sensitive research data.

**Qualitative coding reference:**
- `barichello/openQDA` — early-stage open NVivo alternative (sources/codes/sections/attributes model) — useful as a data-model reference even though it's not production-ready.
- GitHub topic `qualitative-research` has several Whisper+pyannote interview-transcription tools worth studying for the audio→transcript→theme pipeline.

---

## 3. Full System Architecture

```
┌──────────────────────────────────────────────────────────────────────┐
│                        TAURI DESKTOP SHELL                            │
│                                                                        │
│  ┌────────────────────────────────────────────────────────────────┐ │
│  │  FRONTEND (Rust→Wasm+WebGPU canvas core, React+TS chrome)        │ │
│  │                                                                  │ │
│  │   [ Left Panel ]     [ Infinite Canvas ]     [ Right Panel ]     │ │
│  │   Sector tools        - Dataset nodes         Sector data        │ │
│  │   Plugin buttons      - Embedding clusters    connectors         │ │
│  │   Agent controls      - Agent flow graph      Simulation params  │ │
│  │   Similarity toggle   - Transcript/theme map  Report generator   │ │
│  └───────────────────────────┬────────────────────────────────────┘ │
│                    IPC / localhost WebSocket                          │
│  ┌───────────────────────────▼────────────────────────────────────┐ │
│  │  APP BACKEND (Native Rust — Tauri core)                          │ │
│  │  File system, OS access, plugin .zip extraction, process spawn   │ │
│  └───────────────────────────┬────────────────────────────────────┘ │
└──────────────────────────────┼────────────────────────────────────────┘
                    Spawns / manages as sidecars
                                │
        ┌───────────────────────┼───────────────────────┐───────────────┐
        ▼                       ▼                       ▼               ▼
┌───────────────┐     ┌──────────────────┐     ┌──────────────────┐  ┌──────────────┐
│ AGENT ORCHES-  │     │ EMBEDDING &       │     │ TRANSCRIPTION &   │  │ REPORT       │
│ TRATOR         │     │ VECTOR SERVICE    │     │ QUALITATIVE CODING │  │ GENERATOR    │
│ (Python,       │     │ (Python, local    │     │ (Whisper/          │  │ (Python,     │
│ LangGraph)     │     │ model or API,     │     │ faster-whisper +   │  │ Jinja2/docx- │
│ - Tool registry│     │ LanceDB)          │     │ pyannote + LLM     │  │ templates,   │
│ - Plan & route │     │ - Embed datasets  │     │ theme extraction)  │  │ pulls from   │
│ - Calls sandbox│     │ - UMAP projection │     └──────────────────┘  │ plugin       │
└───────┬────────┘     │ - Cosine sim graph │                          │ report_templates│
        │              │ - Toggle-aware:    │                          └──────────────┘
        │              │   skip if disabled │
        │              └──────────────────┘
        ▼
┌────────────────────────────────────────────────────┐
│ SANDBOXED CODE EXECUTION (E2B / Firecracker microVM) │
│ - Runs & modifies R / Python analysis scripts        │
│ - Isolated per session, no host FS access             │
│ - Results returned as structured JSON, not raw code   │
└────────────────────────────────────────────────────┘

        ┌─────────────── EXTERNAL DATA CONNECTORS ────────────────┐
        │ NASA Earthdata/GIBS · ISRO Bhuvan · api.nasa.gov ·       │
        │ sector-specific plugin APIs (finance, biotech, geo, etc.)│
        │ + per-plugin KNOWLEDGE BANK (curated dataset/link index) │
        └───────────────────────────────────────────────────────┘
```

---

## 4. Data-Flow Pipelines (per workflow)

### A. Drop a dataset onto the canvas
1. User drags file (CSV, image set, PDF corpus, audio, etc.) onto canvas → Tauri backend saves to local workspace dir.
2. Backend detects file type → routes to the matching plugin's ingestion tool (or a default ingester).
3. **Similarity-toggle check** (new — see 4A.1): if embedding/clustering is enabled for this session and this drop wasn't flagged "skip," continue to step 4; otherwise the node is placed at the drop point with no embedding, no similarity edges, and a manual "Embed now" action available later.
4. Embedding service generates vector embeddings for the dataset (row-level, doc-level, or file-level depending on type).
5. UMAP reduces embeddings to 2D coordinates (using incremental `transform()` against the existing projection — see 5.5 — so existing nodes don't jump).
6. Coordinates + cosine-similarity edges are sent back to the frontend as JSON.
7. Wasm/WebGPU canvas renders each dataset as a node, positions nodes by projected coordinates, and draws similarity edges above a configurable threshold.

### A.1 Similarity-toggle specification (new)
Two levels of control, both required:
- **Global session toggle** — a switch in Settings (and mirrored as a quick-access icon near the canvas): "Auto-embed & cluster new drops." Default **on**. When off, every new drop behaves like step 3's "skip" branch until turned back on; existing embeddings/edges on canvas are untouched.
- **Per-drop override** — the drop/import dialog (and the right-click "Import as…" menu for drag-drop) includes a checkbox "Skip embedding for this item," which overrides the global toggle for that one file — for sensitive material or raw reference files the researcher doesn't want vectorized yet.
- A node with no embedding is visually distinct (e.g., dashed border, "not analyzed" badge) so it's clear at a glance which nodes are and aren't participating in the similarity graph.
- Any un-embedded node can be embedded later via a manual "Analyze / Embed" action in its context menu — this is the same tool as automatic ingestion, just user-triggered instead of drop-triggered.
- This state (embedded vs. not) is part of the node's saved metadata, not just a UI flag, so it survives save/reload.

### B. Agent-driven multi-step analysis (the "combinatorial tool use" workflow)
1. User issues a natural-language research goal (e.g., "compare these two datasets and flag anomalies").
2. LangGraph orchestrator plans a sequence of tool calls, choosing from the registered tool set (including R scripts from active plugins, and any plugin knowledge-bank references relevant to the goal — see 4F).
3. If an existing R tool doesn't fit, the agent proposes a **modified version** of the script — this modification is shown to the user as a diff before execution (human-in-the-loop checkpoint), unless the user has pre-approved auto-execution for low-risk operations.
4. Approved code runs inside the E2B/Firecracker sandbox — never on the host machine.
5. Results (data, plots, tables) stream back to the orchestrator, which decides the next step or returns a final answer.
6. Every step is logged to the graph's checkpoint history — this becomes your audit trail and lets users rewind/inspect agent reasoning on the canvas (as a node graph, using the `workflow-template`-style visualization).

### C. Audio → thematic coding (psych/social/business research)
1. Audio dropped on canvas → sent to Whisper/faster-whisper (local or sidecar) for transcription, with pyannote for speaker diarization.
2. Transcript segments are embedded and clustered (same embedding pipeline as A, subject to the same toggle).
3. An LLM pass (Gemma or your chosen model) proposes candidate codes/themes per segment, following an open→axial→selective coding structure if the user wants grounded-theory-style analysis.
4. Proposed codes render on canvas as tags attached to transcript nodes; user can accept, edit, or merge codes — this becomes the equivalent of NVivo's coding workflow, but spatial.

### D. Environmental Impact Assessment / simulation
1. Right-panel sector connector (NASA Earthdata/GIBS, ISRO Bhuvan, or custom API) pulls remote-sensing/environmental datasets for a specified region/time window.
2. Data is cached locally, embedded/indexed like any other dataset (so it participates in the same similarity graph).
3. Agent selects or writes a simulation script (R/Python) run in the sandbox — e.g., land-use change modeling, pollutant dispersion.
4. Output (time series, raster overlays, risk scores) renders as a new canvas node, linked back to its source dataset node.

### E. Plugin loading (sector add-ons)
1. User drops a `.zip` (e.g., `bio_tech_plugin.zip`) containing `plugin.json` + `agent_tools.py`/`.R` + `assets/` + (new) `knowledge_bank/` + (new) `report_templates/`.
2. Tauri's Rust core extracts it to a local plugin directory — no code from the zip is ever executed in the frontend.
3. The orchestrator reads `plugin.json`, registers the backend tool(s) into the agent's tool registry (sandboxed), and indexes the `knowledge_bank` manifest into LanceDB under a plugin-scoped namespace (see 4F).
4. The frontend reads the `ui_components` schema from the same file and renders the sector's dedicated left/right-panel buttons and forms via the dynamic component factory — no recompilation needed.
5. The frontend also reads the `report_templates` list and adds them to the right-panel "Generate Report" menu, scoped to the active plugin.

### F. Knowledge bank + report generation (new)
1. A plugin's `knowledge_bank/index.csv` lists reference entries: e.g., `id, title, type, url_or_path, tags, description` — links to external datasets, papers, or bundled reference files the plugin ships with.
2. On plugin load, this CSV is parsed and each row is embedded (title + description + tags) into the same LanceDB store, tagged with the plugin's ID and `source: knowledge_bank`, so these entries can surface as similarity neighbors to the researcher's own dropped data — e.g., a dropped satellite image cluster might surface a relevant reference paper from the plugin's knowledge bank without the researcher searching for it.
3. When a researcher (or the agent) requests a report — either from the right-panel "Generate Report" button or as an agent tool call ("write up these findings") — the report generator:
   a. Selects a template from the invoking plugin's `report_templates/` folder (each template is a Jinja2-style `.md` or `.docx` skeleton with named placeholder sections, e.g., `{{ methodology }}`, `{{ findings_table }}`, `{{ source_citations }}`).
   b. Populates placeholders from canvas state: selected node(s), their linked source nodes, any agent-generated summaries/analyses tied to those nodes, and knowledge-bank entries that were surfaced as relevant.
   c. Every populated section keeps a citation link back to the originating canvas node — mirroring the same "auditable, not asserted" principle used for agent summaries in Section 10's business-researcher walkthrough — so the report is traceable back to the workspace, not a black-box write-up.
   d. Output is rendered as a new canvas node (a "Report" node type) *and* exported to the chosen format (`.md`/`.docx`/`.pdf` depending on template type — see the `docx`/`pdf` handling notes in Section 6).
4. This makes the plugin package genuinely three-part, matching your original vision: **UI additions** (`ui_components`) + **backend tools/analysis** (`agent_tools.py`/`.R`) + **domain knowledge and output templates** (`knowledge_bank/`, `report_templates/`) — a plugin doesn't just add a button, it adds what the button knows and what it produces.

---

## 5. Suggested Build Order (de-risking the highest-effort parts first)

1. **Canvas MVP** — fork tldraw or a Rust/Wasm canvas project; get drag-drop-pan-zoom working with plain file nodes.
2. **Embedding + similarity layer** — wire in embeddings → UMAP → node positioning for one dataset type (e.g., CSV/text) before generalizing. Build the similarity toggle (4A.1) at the same time as the base pipeline, not after — retrofitting an off-switch onto an always-on pipeline is more work later.
3. **Sandboxed execution** — stand up E2B (or self-hosted Firecracker) and get one hardcoded R analysis tool running end-to-end from the canvas.
4. **Agent orchestration** — LangGraph wrapping the above tool, single-step first, then multi-step planning.
5. **Plugin system v1** — formalize the `plugin.json` schema (UI + backend tools) once you know what a "real" tool/UI pairing looks like from step 3–4.
6. **Plugin system v2 — knowledge bank & report generation** — extend the manifest and loader from step 5 to support `knowledge_bank/` indexing and `report_templates/` (Section 4F, 6). Build this once, on the example plugin, before writing sector-specific plugins.
7. **Transcription/coding + simulation/EIA modules** — build as plugins using the system from steps 5–6, rather than bespoke features.

---

## 5.5 Performance & Observability Layer

Smoothness isn't automatic from choosing Rust+wgpu — it comes from specific engineering practices, and you need visibility into every subsystem to know what's actually causing a slowdown before you can patch it.

### Rendering-side techniques (client)
- **Spatial indexing (quadtree/R-tree)** — only render/hit-test nodes inside the current viewport.
- **Level-of-detail (LOD)** — zoomed-out views render simplified/clustered node glyphs instead of full detail; expand detail as the user zooms in.
- **Incremental UMAP** — use UMAP's `transform()` to add new points to an existing projection instead of recomputing the full layout on every dataset drop; avoids existing nodes "jumping."
- **Off-main-thread layout math** — embedding generation and UMAP recomputation run in a Web Worker (or the Rust backend), never blocking the render loop.
- **GPU instancing** — draw repeated node shapes in batched draw calls rather than one draw call per node.

### A unified telemetry layer (the "management thingy")
Treat this as its own architectural component, not an afterthought — a thin instrumentation layer that every subsystem reports into:

| Subsystem | What to instrument | Where it plugs in |
|---|---|---|
| Canvas renderer | Frame time (target: <16ms/60fps), draw-call count, node count in viewport | WebGPU timestamp queries, exposed to a debug HUD |
| Agent orchestrator | Per-step latency, tool-call duration, plan length | LangGraph checkpoints already log this — surface it, don't discard it |
| Sandbox execution | Script runtime, memory usage, timeout/failure rate | E2B execution metadata |
| Embedding/vector service | Embedding generation time, UMAP recompute time, query latency, toggle-skip rate | Wrap each call with timing spans |
| Plugin scripts | Per-plugin execution time and error rate | Tag every sandboxed run with its originating `plugin_id` |
| Report generator | Template render time, section-population failures (missing data) | Tag with `plugin_id` + `template_id` |

Route all of this through a standard structured-logging/metrics format (**OpenTelemetry** is the pragmatic default — has Rust, Python, and JS SDKs, so it spans your whole stack) into a local dashboard (even a simple Grafana instance or an in-app debug panel for v1). The goal: when something feels laggy, you can immediately see *which* subsystem — render loop, a specific plugin's R script, embedding recompute, agent planning, report generation — is the actual cause, instead of guessing.

### Making it patchable in isolation
This is where your plugin architecture (Section 4E/4F) pays off twice: because plugins are already sandboxed and zero-recompile, a slow or broken plugin can be **disabled or rate-limited independently** without touching the core app. Extend the same principle to core subsystems:
- **Feature flags** around expensive operations (e.g., "disable live re-layout above N nodes, fall back to static grid") so you can degrade gracefully under load rather than freezing.
- **Per-subsystem resource budgets** (e.g., a sandbox execution gets a hard timeout + memory cap) so one runaway agent tool call can't take down the whole session.
- **Circuit breakers** on external data connectors (NASA/ISRO/etc.) — if a sector API is slow or down, fail that one plugin's data pull without blocking the rest of the canvas.

---

## 6. Plugin Manifest Schema (extended — v2)

The original manifest covered UI + backend tool registration. This is the full v2 shape, adding the knowledge bank and report templates your vision called for.

```
example-biotech-plugin.zip
├── plugin.json                 # manifest — see schema below
├── agent_tools.py               # backend tools registered into the agent's tool registry
├── agent_tools.R                # optional R-side tools
├── assets/                      # icons, static UI assets
├── knowledge_bank/
│   ├── index.csv                 # id,title,type,url_or_path,tags,description
│   └── local_refs/               # optional bundled reference files (PDFs, small datasets)
└── report_templates/
    ├── eia_summary.md.j2         # Jinja2-style markdown template
    └── findings_report.docx.j2   # docx template (populated via python-docx + Jinja2 tags)
```

**`plugin.json` schema:**

```json
{
  "plugin_id": "example-biotech",
  "name": "Biotech Sequence Toolkit",
  "version": "1.0.0",
  "sector": "biotech",
  "ui_components": {
    "left_panel": [
      { "id": "run_mutation_analysis", "label": "Mutation Analysis", "tool": "mutation_analysis" }
    ],
    "right_panel": [
      { "id": "structure_predict", "label": "Predict Structure", "tool": "structure_prediction" }
    ],
    "node_types": [
      { "type": "molecule_viewer", "renderer": "assets/molecule_viewer.js" }
    ]
  },
  "backend_tools": [
    { "name": "mutation_analysis", "entry": "agent_tools.py:run_mutation_analysis", "sandbox_tier": "e2b" },
    { "name": "structure_prediction", "entry": "agent_tools.py:predict_structure", "sandbox_tier": "e2b" },
    { "name": "quick_transform", "entry": "agent_tools.py:normalize_sequence", "sandbox_tier": "wasm" }
  ],
  "knowledge_bank": {
    "index": "knowledge_bank/index.csv",
    "local_refs_dir": "knowledge_bank/local_refs/",
    "embed_fields": ["title", "description", "tags"],
    "namespace": "example-biotech"
  },
  "report_templates": [
    {
      "id": "eia_summary",
      "label": "EIA Summary Report",
      "file": "report_templates/eia_summary.md.j2",
      "output_formats": ["md", "pdf"],
      "sections": ["methodology", "findings_table", "risk_overlay_image", "source_citations"]
    },
    {
      "id": "findings_report",
      "label": "Full Findings Report (Word)",
      "file": "report_templates/findings_report.docx.j2",
      "output_formats": ["docx"],
      "sections": ["executive_summary", "methodology", "findings_table", "appendix_sources"]
    }
  ],
  "permissions": {
    "network": ["nasa.earthdata.example.com"],
    "filesystem": "sandbox-scoped-only"
  }
}
```

**`knowledge_bank/index.csv` shape:**

```csv
id,title,type,url_or_path,tags,description
kb001,"Global Land-Use Change Dataset 2020-2025","dataset","https://example.org/landuse2025","landuse;satellite;change-detection","Annual land-use classification rasters for change-detection workflows."
kb002,"Pollutant Dispersion Modeling Primer","paper","local_refs/dispersion_primer.pdf","pollution;simulation;methodology","Reference methodology for the dispersion simulation tool bundled with this plugin."
```

Notes on the extension:
- `sandbox_tier` on each backend tool routes it to either the lightweight Extism/wasmtime sandbox (`wasm`) or the full E2B microVM (`e2b`), per Section 7.4's two-tier model — declared per-tool in the manifest rather than hardcoded, so plugin authors opt into the right tier.
- `knowledge_bank.embed_fields` lets a plugin author control exactly what text gets embedded per reference entry (title/description/tags is a sane default; a plugin could add `abstract` for papers, etc.).
- `report_templates[].sections` is declarative so the frontend's report-generation UI can show a checklist of "what will be included" before generating, and so the report generator knows which canvas-state slots to populate.
- `permissions` (network/filesystem) is the capability-scoping mechanism referenced in Section 7.4 — a plugin only gets what it explicitly declares and the user approves at install time.

### 6.1 Manifest v3: `kind: "block"` (planned, P2–P3)

A block produced from a paper (or written by hand) declares typed ports, runtime and trust instead of free-form `backend_tools`. The TypeScript contract is `packages/types/src/block.ts` (`BlockManifest`); the Python mirror is `services/common/are_types/block.py`. Key fields: `source` (paper, repo@commit, weights with hashes and licences), `inputs`/`outputs` (`PortSpec` with a data type from `packages/types/src/data.ts` plus metadata constraints such as spacing, CRS, bands, units), `params`, `runtime` (`tier`, `image`, `gpu`, `cpu_fallback`, `network: "none"`), `trust` (level + verification report) and `license`. Validator support in `packages/plugin-sdk/validator.py` is an approval-gated change (CONTRIBUTING.md §2) and has not been made yet; v2 manifests remain valid.

Installing plugins (`/api/plugins/install/{zip,github,folder}`) now validates the manifest before touching `plugins/`, rejects non-slug ids (path traversal), refuses symlinks and oversized archives, and resolves a GitHub repo's default branch or an explicit `/tree/<ref>[/<path>]` (`services/orchestrator/plugin_install.py`).

---

## 7. Implementation Deep-Dive: Build Tooling, Real-World Gotchas & Testing

### 7.1 The actual Rust→Wasm→WebGPU build workflow
This is the real toolchain (not just the concept) you'd be working with day to day:
- `rustup target add wasm32-unknown-unknown` — adds the Wasm compile target.
- `wgpu` crate for the rendering core (cross-platform, maps to Vulkan/Metal/DirectX12 natively, and to WebGPU in-browser).
- `wasm-bindgen` + `wasm-pack` — generate the JS/TS bindings that let your React shell call into the Rust/Wasm canvas core and vice versa.
- `web-sys` — gives Rust typed access to browser APIs (canvas element, WebGPU device, etc.).
- Reference tutorial: Ben Hansen's "Learn Wgpu" (sotrh.github.io/learn-wgpu) is the most-cited walkthrough for exactly this pipeline, worth going through before writing your own renderer.
- Dev loop: `cargo build --target wasm32-unknown-unknown`, then `wasm-bindgen --out-dir <dir> --web <path>.wasm` to regenerate bindings — wire this into a watch script (or Vite plugin) so it's not a manual step every change.

### 7.2 ⚠️ Critical risk: WebGPU support inside Tauri's webview is not guaranteed
Tauri renders your frontend using the **OS's installed system webview**, not a bundled browser — WKWebView (macOS), WebView2 (Windows), WebKitGTK (Linux). This is *why* Tauri apps are small, but it means WebGPU availability is inherited from the OS/webview version, not from your app:
- **Windows** — WebView2 tracks Chromium closely; WebGPU support is solid from Chromium 113+.
- **macOS** — WKWebView only reliably has WebGPU enabled by default from macOS Tahoe 26 (2026) onward. Older macOS versions may not expose it at all, and there is currently no documented Tauri config flag to force-enable it (open GitHub issues confirm this is still unresolved as of mid-2026).
- **Linux** — WebKitGTK's WebGPU support is inconsistent across distros; also not currently exposed as a Tauri setting.

**Mitigation (non-optional, build this in from day one):**
1. Treat WebGL2 as a *first-class* render path, not a fallback you bolt on later — `wgpu` itself can target WebGL2, so this is a build-time feature flag, not a rewrite.
2. Feature-detect `navigator.gpu` at app startup and route to the WebGL2 path automatically when WebGPU isn't available.
3. Test on real macOS and Linux machines (not just your dev machine) early in the build — don't assume "desktop app" means consistent GPU API access.
4. If a browser/web version of ARE is ever on the roadmap, it sidesteps this entirely — WebGPU support in actual browsers (not embedded webviews) is now solid across Chrome/Edge/Firefox/Safari.

### 7.3 Testing strategy (what actually works for this stack)
- **Rust/Wasm unit tests** — `wasm-bindgen-test` + `wasm-pack test`, run headless in Chrome/Firefox. Known friction: headless launches are flaky across systems, and WebGPU-in-test requires extra software-renderer flags that aren't well documented — budget time for this, it's a common complaint even in mature Wasm projects (e.g., the `wgpu` project itself has open issues about it).
- **Frontend (React/TS) unit tests** — standard Vitest/Jest, nothing unusual here.
- **End-to-end tests** — this is the part that trips people up with Tauri specifically: **standard Playwright does not work on macOS or Linux**, because it requires Chrome DevTools Protocol, which only WebView2 (Windows) supports. For cross-platform e2e you need `tauri-driver` + a WebDriver client (the Rust `thirtyfour` crate is the common choice), which is less mature and more fiddly to set up than Playwright. Newer community tools (`tauri-plugin-playwright`) are emerging to bridge this gap — worth evaluating, but treat as early-stage rather than a settled solution.
- **Visual/render regression** — for the canvas itself, use pixel-diff testing with a tolerance threshold (WebGPU rendering isn't bit-identical across GPU vendors/drivers, so exact-match screenshot diffing will produce false failures).
- **Agent/orchestration testing** — LangGraph's checkpointing gives you replayable execution traces "for free" — write tests that replay a checkpointed run and assert on the final state/tool-call sequence, rather than trying to mock every LLM call.
- **Sandbox execution testing** — test the E2B/sandbox boundary itself (can a malicious script escape, exhaust resources, or access the host FS) as its own dedicated security test suite, separate from feature tests.
- **Plugin manifest testing (new)** — validate `plugin.json` against a JSON Schema at load time (reject malformed manifests before extraction touches the tool registry); test the knowledge-bank CSV parser against malformed/missing-column CSVs; test report-template rendering against templates with missing/extra placeholder sections so a bad template fails loudly instead of producing a silently incomplete report.

### 7.4 Refined addon/plugin architecture: add a WASM sandboxing layer

The original design (JSON blueprint + backend Python/R script) is directionally right but under-specifies **how** the backend script itself gets sandboxed beyond "runs in E2B." For lighter-weight plugin logic — data transforms, UI-adjacent computation, anything that isn't a full R/Python analysis — there's a better-fit tool than routing everything through a heavy microVM:

- **Extism** (built on `wasmtime`) — a framework specifically for running untrusted, third-party plugin code safely, with capability-based permissions (a plugin only gets the specific host functions you explicitly grant it — no ambient filesystem/network access unless you allow it). Plugins can be written in any language that compiles to Wasm (Rust, Go, JS/TS, C++, and more), run in-process at near-native speed (no microVM boot overhead), and support hot-reload.
- **Recommended split:**
  - **Extism/wasmtime** — sandboxes plugin-provided UI logic, data transforms, and lightweight tool code (fast, in-process, fine-grained permissions). Declared via `sandbox_tier: "wasm"` in the manifest (Section 6).
  - **E2B/Firecracker** — reserved for heavier R/Python analysis scripts and anything the agent is actively writing/modifying (needs a full language runtime, not just a Wasm-compilable one — R doesn't compile to Wasm, so this tier is still required for your R-analysis workflows specifically). Declared via `sandbox_tier: "e2b"`.

This two-tier sandbox (cheap/fast Wasm sandbox for most plugin logic, heavier microVM only for actual R/Python execution) is a more efficient and more secure architecture than sending every plugin operation through E2B, and it directly serves your "management thingy" goal from earlier — a misbehaving Extism plugin can be revoked/killed instantly since it never had broad capabilities to begin with.

**Third tier — local container (v3, P2; implemented 2026-09-30, approved by the user under CONTRIBUTING.md §2, DECISION-010).** Paper-derived blocks need a full Python environment and often a local GPU, which neither Extism nor remote E2B provides. Code: `services/sandbox/container/`; security tests: `tests/sandbox-security/test_container_policy.py` (no Docker) and `test_container_tier.py` (real engine).

- **Build phase.** The host downloads the repository archive at the pinned commit (size-capped, safely extracted, never executed). A build container runs on an `--internal` container network (Podman preferred, Docker also supported; DECISION-012) with no route out; its only exit is a per-build proxy container (`tools/proxy.py`) that allows an allowlist of hosts (PyPI, download.pytorch.org, conda, Hugging Face, GitHub and its download hosts, Zenodo, plus hosts named in the Readiness Report), refuses IP literals, odd ports and hosts that resolve to non-public addresses, and logs every decision. External DNS does not resolve inside the build network. The build container drops all capabilities. Dependencies install with a bounded, rule-based repair loop that only edits ARE's copy of the dependency list or the base image (never repository code). CPU builds plan the install first (`pip --dry-run --report`) and pin the `+cpu` build of any torch package pip would otherwise take from PyPI as a CUDA build (about 5 GB of NVIDIA libraries, which also made saving the image time out in the first Podman pilot); the CPU index and the pins are also passed as `PIP_EXTRA_INDEX_URL`/`PIP_CONSTRAINT`, so a `setup.py` that runs `pip install` itself gets them too (MedSAM's installs monai with CUDA constraints that way); any CUDA libraries that still end up in a CPU build are listed in the build notes. A corrupted or interrupted download is retried once before the build is reported as needing a human. Conda environment files are found by name or content; from a `conda env export` only the packages the code imports are kept, at their recorded versions, on the recorded Python version. When a repository declares no or incomplete dependencies, the builder installs the third-party modules its code imports (found with `ast` on the host, mapped to PyPI names; `services/sandbox/container/deps.py`). After the image is saved, a smoke test imports the repository's packages and core modules in the run sandbox (no network); an image that fails it is not kept. Weights are fetched inside the container (no tokens are passed in; gated models are skipped) and every pickle file is scanned statically (`tools/picklescan.py`, opcode walk, no unpickling); a dangerous import blocks the image. The container is committed as `are-block/<id>:<commit>`.
- **Run phase.** `--network none`, read-only root with a small tmpfs, `--cap-drop ALL`, `no-new-privileges`, user `nobody`, memory/CPU/process limits, only `/in` (read-only) and `/out` mounted, an explicit minimal environment (nothing inherited from the host), a timeout that kills and removes the container, and GPU passthrough only when requested and available. macOS gets CPU-only (no GPU inside containers there).

---

## 7.5 Refined choice: LanceDB over Qdrant for the embedding store

Confirming the earlier recommendation with the actual tradeoff: **Qdrant** is a full client-server database (self-hosted or cloud) with more advanced filtering and horizontal scaling — the right choice if ARE ever becomes a multi-user server product. **LanceDB** is embedded — it runs *inside* your application process with zero separate infrastructure, built on a disk-efficient columnar format, and natively supports multimodal data (text, image, audio embeddings together) — which matches ARE's local-first Tauri desktop architecture much more directly than standing up a separate database service per user machine. Start with LanceDB; only introduce Qdrant if/when you build a hosted multi-user version. Knowledge-bank entries (Section 4F) are stored in the same LanceDB instance under a plugin-scoped namespace, so a single similarity query can return both the researcher's own data and relevant plugin reference material together.

---

## 7.6 Refining the built-in qualitative-research feature

Rather than freeform LLM tagging, model the thematic-coding module on the actual data structure real QDA tools use (validated against `barichello/openQDA`'s design and standard grounded-theory practice), since this gives you compatibility with researchers' existing mental models and potential import/export to tools like REFI-QDA-compliant formats later:
- **Sources** — the raw files (transcripts, documents, images).
- **Codes** — the tags/themes applied to a **section** of a source (not the whole source) — this section-level granularity is what makes quote-level analysis possible.
- **Codebook** — the evolving hierarchy of codes (supports open → axial → selective coding for grounded-theory-style work, or a flat/simple tag list for lighter thematic analysis).
- **Memos** — free-text researcher notes attached to codes or sources, for methodological reflexivity — a feature simpler tools (like Taguette) explicitly lack, and one your canvas format is well-suited to support spatially (memos as sticky notes near their source node).

---

## 8. Project File Structure

A realistic monorepo layout for the Tauri + Rust/Wasm + React + Python stack:

```
are/
├── apps/
│   ├── desktop/                    # Tauri shell
│   │   ├── src-tauri/
│   │   │   ├── src/
│   │   │   │   ├── main.rs
│   │   │   │   ├── commands/       # IPC command handlers exposed to frontend
│   │   │   │   ├── plugin_loader/  # .zip extraction, plugin.json + knowledge_bank + report_templates parsing
│   │   │   │   └── sidecar.rs      # spawns/manages Python backend process
│   │   │   ├── Cargo.toml
│   │   │   └── tauri.conf.json
│   │   └── src/                    # React + TS chrome (panels, forms, app shell)
│   │       ├── components/
│   │       │   ├── panels/         # Left/right sector panels
│   │       │   ├── plugin-ui/      # Dynamic component factory (renders plugin.json)
│   │       │   ├── report-ui/      # Report-generation menu + section-preview checklist
│   │       │   └── canvas-host/    # Wraps/embeds the Wasm canvas module
│   │       ├── hooks/
│   │       └── App.tsx
│   └── canvas-engine/               # Rust + wgpu, compiled to Wasm
│       ├── src/
│       │   ├── render/             # WebGPU/WebGL2 render pipeline
│       │   ├── layout/             # Spatial index (quadtree), LOD logic
│       │   ├── nodes/              # Dataset/transcript/agent-flow/report node types
│       │   └── lib.rs              # wasm-bindgen entry points
│       └── Cargo.toml
│
├── services/
│   ├── orchestrator/                # Python, LangGraph agent
│   │   ├── graph/                  # Node/edge definitions, planning logic
│   │   ├── tools/                  # Registered tool wrappers (calls sandbox)
│   │   └── checkpoints/            # Execution history/audit trail storage
│   ├── embeddings/                  # Embedding + UMAP + LanceDB service
│   │   ├── embed.py
│   │   ├── project.py              # UMAP incremental transform
│   │   ├── toggle.py               # similarity-toggle state (global + per-node)
│   │   └── store.py                # LanceDB read/write (researcher data + knowledge-bank namespace)
│   ├── transcription/               # Whisper/faster-whisper + pyannote + coding
│   │   ├── transcribe.py
│   │   ├── diarize.py
│   │   └── theme_coder.py
│   ├── reports/                      # Report generation service (new)
│   │   ├── render.py                # Jinja2 template population from canvas state
│   │   ├── exporters/               # md → pdf, md/docx → docx exporters
│   │   └── citation_tracker.py      # links populated sections back to source canvas nodes
│   └── sandbox/                     # E2B session management, resource limits
│       └── sessions.py
│
├── plugins/                         # Installed sector plugins (user data dir at runtime)
│   └── example-biotech/
│       ├── plugin.json
│       ├── agent_tools.py
│       ├── assets/
│       ├── knowledge_bank/
│       │   ├── index.csv
│       │   └── local_refs/
│       └── report_templates/
│           ├── eia_summary.md.j2
│           └── findings_report.docx.j2
│
├── packages/                        # Shared code
│   ├── types/                      # Shared TS types (plugin schema, node schema, report schema)
│   └── plugin-sdk/                 # Extism/wasmtime plugin SDK for third-party devs
│
├── telemetry/                       # OpenTelemetry config, dashboards
│
└── tests/
    ├── e2e/                        # tauri-driver / WebDriver tests
    ├── canvas/                     # wasm-bindgen-test suites
    ├── plugin-schema/              # plugin.json / knowledge_bank / report_template validation tests
    └── sandbox-security/           # Dedicated sandbox-escape test suite
```

---

## 9. UX & Interaction Design

### Why spatial, and what validates it
This isn't a novel bet — it's a proven pattern for research-adjacent work specifically. Tools like **Obsidian Canvas**, **Scrintal**, and **Heptabase** exist because linear documents and folders don't match how researchers actually think while exploring a problem — spatial position, grouping, and proximity carry meaning that a list view discards. A neuroscience researcher who switched from Obsidian's separate graph view to Scrintal's canvas-as-workspace described it as no longer needing to "switch views" to see connections — the workspace *is* the graph. **Storyflow**, a newer canvas tool built specifically for UX researchers, goes further: it puts interview transcript cards, theme cards, and AI synthesis output all on the same canvas — which is structurally close to what ARE does for a broader set of research types (quant datasets, qualitative transcripts, simulations) rather than just UX interviews.

ARE's differentiator over all of these: the canvas layout isn't manually arranged by the user — it's **generated from the actual semantic content** (embeddings) of what's dropped in, so relationships are discovered, not just diagrammed — while still letting the researcher turn that layout off entirely for a given drop or session (Section 4A.1) when they want manual control.

### The core interaction loop
1. **Drop** — drag a file (or connect a sector data source) onto the canvas.
2. **See it placed** — if similarity-clustering is enabled, the node appears positioned near semantically related material already on the canvas, with similarity edges to its nearest neighbors (and, if a relevant plugin knowledge-bank entry exists, that surfaces as a neighbor too). If disabled, the node stays where dropped, visually marked as "not analyzed."
3. **Ask or act** — either manually invoke a tool from the left/right panel, or describe a goal in natural language for the agent to plan and execute.
4. **Watch the agent work** — multi-step agent plans render as a visible flow graph on the canvas itself (not a hidden log), so the researcher can see what's happening and intervene.
5. **Review and approve** — any agent-proposed code modification appears as a diff card on canvas requiring explicit approval before execution (configurable to auto-approve for low-risk, pre-approved operation types).
6. **Annotate and connect** — researcher adds memos, manually draws additional connections, or regroups nodes — these manual edits coexist with the automatic embedding-driven layout (auto-layout can be locked per-node once a researcher manually repositions something).
7. **Generate a report** (new) — from the right panel or a natural-language request, pick a template from the active plugin(s), preview which sections will populate from current canvas selections, and export — the resulting report is itself a canvas node, linked back to every source it drew from.

### Layout structure
- **Center: the infinite canvas** — the primary workspace, dataset/transcript/simulation/report nodes, similarity edges, and the visible agent-flow graph.
- **Left panel: sector tools & plugins** — buttons for the researcher's active sector plugins (e.g., "Transcribe Interview," "Run EIA Simulation," "Pull NASA Layer") — populated dynamically from each plugin's `ui_components` schema.
- **Right panel: context & data connectors** — properties of the currently selected node, sector-specific data source connectors, simulation/analysis parameters, and the report-generation menu.
- **Bottom/collapsible: agent console** — natural-language input for issuing research goals, plus the running log of agent steps (mirrors what's shown spatially on canvas, for people who want a linear view too).
- **Settings: similarity toggle** — global on/off for auto-embed-and-cluster, described in 4A.1, lives here alongside a plugin manager (install/enable/disable/revoke permissions per plugin).
- **Zoom levels carry meaning, not just scale** — zoomed out shows cluster-level summaries (LOD, per Section 5.5); zoomed into a cluster reveals individual dataset/transcript nodes; zoomed into a single node reveals its detail view (raw data preview, transcript text, simulation output, or rendered report).

### Onboarding consideration
Because the "why is this node here" question (driven by an invisible embedding calculation) can be confusing without explanation, first-run UX should include a lightweight explainer — e.g., hovering a similarity edge shows *why* two nodes are connected (top contributing features/terms), not just that they are. This single feature is what turns "mysterious AI layout" into "trustworthy research tool."

---

## 10. Sector-Specific Walkthroughs

### Environmental science / EIA researcher
Drops in satellite imagery pulled from the NASA/ISRO connector plugin for a target region + time range. ARE embeds and clusters the imagery alongside any existing local sensor data the researcher has, and surfaces a relevant methodology paper from the plugin's knowledge bank. The researcher asks the agent to "assess land-use change risk for this region over 5 years" — the agent plans a sequence: pull historical layers → run a change-detection script (existing or agent-modified R tool) in the sandbox → output a risk-scored overlay rendered as a new canvas node linked to its source imagery. Right panel shows connector status and simulation parameters (time window, resolution, thresholds). The researcher then generates an "EIA Summary Report" from the plugin's template, which pulls the risk overlay, methodology notes, and source citations automatically.

### Social/psychology researcher (qualitative)
Drops in interview audio files. ARE transcribes + diarizes each one, embeds transcript segments, and clusters conversationally-similar segments across interviews (e.g., all segments where participants discuss "financial stress" cluster together even across different interviews). The agent proposes candidate codes for each cluster following open-coding conventions; researcher reviews, accepts/edits/merges codes into an evolving codebook (right panel), and adds memos (left as sticky notes near source transcripts) — directly mirroring what dedicated QDA tools do, but with the added benefit that thematic clusters are visually apparent before any manual coding starts.

### Business / market researcher
Drops in a mix of survey CSVs, competitor reports (PDF), and call transcripts. Embedding clustering surfaces, for example, that a cluster of customer complaints in the survey data semantically overlaps with themes in the support-call transcripts — a connection that would take manual cross-referencing to find otherwise. Agent can be asked to "summarize the top three friction points across all sources," triggering multi-source retrieval + synthesis, with the resulting summary rendered as a node linked to every contributing source (so the summary is auditable, not just asserted).

### Biotech / life sciences researcher
Drops in protein sequence datasets via a biotech sector plugin (as sketched in the Section 6 `plugin.json` example). The plugin registers domain-specific tools (mutation analysis, structure prediction calls), a curated knowledge bank of reference sequences/papers, and a custom `InfiniteCanvasNode` type (`molecule_viewer`) so results render as specialized visual nodes rather than generic data cards — demonstrating why the plugin system needs to support custom node *rendering*, domain reference data, and *not just* custom backend tools.

---

## 11. Positioning vs. Tableau (and where the overlap actually is)

Tableau in 2026 is a mature, low-code **business intelligence** platform: drag-and-drop dashboard building on top of governed, already-structured data, with an increasingly AI-agentic layer (Tableau Agent/Pulse) added on top for natural-language querying of dashboards, plus deep enterprise data-connector and governance tooling. It's built around **VizQL** — the assumption is you already know your tables and relationships; Tableau's job is turning that into an interactive chart fast.

| | **Tableau** | **ARE** |
|---|---|---|
| Primary use case | Visualizing already-structured, trusted data for business reporting/dashboards | Exploring raw, messy, multi-modal research material before you know what it means |
| Data assumption | Clean tables, defined schema/relationships | Unstructured & mixed — audio, text, imagery, tabular, simulation output together |
| Core interaction | Drag fields onto chart shelves | Drop files onto a spatial canvas; agent-driven multi-step analysis |
| Relationship discovery | Manual — you define joins/relationships yourself | Automatic (toggleable) — embeddings surface relationships you didn't know to look for |
| Code/analysis extension | Calculated fields, limited scripting (R/Python via TabPy) | Full agentic tool use, agent-modifiable R/Python scripts run in sandbox |
| Qualitative data (interviews, transcripts) | Not a fit — no native support | Native — transcription, diarization, thematic coding built in |
| Domain knowledge & reporting | Dashboards only; no bundled domain reference material | Plugins ship a curated knowledge bank *and* report templates, so findings can be written up in-app |
| Collaboration model | Cloud-hosted, multi-user by default, enterprise governance | Local-first single-researcher by default; multi-user is a later-phase extension |
| Output | Interactive dashboards for stakeholders | A living research workspace + agent-executed analyses + generated reports, not primarily a reporting tool |

**The honest overlap:** both let you visually explore data and both are adding agentic/AI querying layers. If your dataset is already clean and tabular and what you need is a shareable dashboard for stakeholders, Tableau is the better, more mature tool — don't try to out-Tableau Tableau on polished BI dashboards. **Where ARE is actually differentiated** is the pre-dashboard stage: the messy, exploratory phase of research where the data isn't clean yet, spans multiple modalities (audio + text + imagery + simulation), and the researcher doesn't yet know what relates to what. That's a genuinely underserved space — no existing tool combines spatial/embedding-driven discovery, qualitative coding, plugin-delivered domain knowledge, and agentic multi-step analysis (with generated, auditable reports) in one workspace. Position ARE as "where research happens before it's ready for a dashboard," not as a Tableau competitor on Tableau's home turf.

---

## 12. Key Risks to Design Around Early

- **Agent-modified code execution** is the biggest liability surface — always sandbox, always diff-and-confirm for non-trivial modifications, log everything.
- **WebGPU inside Tauri's webview is not guaranteed across OSes** (see Section 7.2) — build WebGL2 as a mandatory fallback from day one, not an afterthought; test on real macOS/Linux hardware early.
- **tldraw's production license** — confirm licensing terms before shipping if you build on it commercially; the Rust/Wasm-native alternatives avoid this entirely but require more engineering.
- **Local model hosting (Gemma, Whisper)** needs real GPU/CPU budgeting — decide early whether v1 targets local-only, cloud-only, or hybrid, since it changes your Tauri sidecar design significantly.
- **Malformed or malicious plugin manifests** (new) — a third-party `plugin.json`, `knowledge_bank/index.csv`, or report template is untrusted input the moment it's not written by you; validate against a JSON Schema before extraction touches the tool registry, sanitize CSV parsing, and never let a report template execute arbitrary code (Jinja2's sandboxed environment, not raw `eval`, for template logic).
- **Report generator overclaiming** (new) — a generated report must only state what's traceable to a canvas node or knowledge-bank entry; the citation-tracking step (4F.3c) is not optional polish, it's what keeps the report generator from producing a confident-sounding but ungrounded write-up.

---

## Changelog (v2 → v3 direction, 2026-09-30)
- Added §0.1: the core becomes the Paper-to-Block Engine plus a Research Objects layer; the similarity layout becomes a lens. Details in `implementation_plan.md`; ADRs DECISION-006 to 009.
- Added §6.1: manifest v3 `block` kind (planned) and the hardened plugin installer (implemented).
- §7.4: documented the planned local container tier and the approval it needs.
- Implemented so far: P0 (installer hardening, shared data/block/object types) and P1 (paper intake: Readiness Report + Method Card, `/api/intake`, Library page).

## Changelog (v1 → v2)
- Added Section 1.1 clarifying that Figma's engine cannot be extracted/forked, and what "matching its architecture" actually means in this plan.
- Added the similarity-toggle specification (global + per-drop), threaded through Sections 0, 3, 4A/4A.1, 9, and 11.
- Added Section 4F (knowledge bank + report generation pipeline) and extended the plugin manifest schema in Section 6, replacing the old single-paragraph plugin description.
- Updated the system architecture diagram (Section 3), file structure (Section 8), build order (Section 5), performance/telemetry table (Section 5.5), sector walkthroughs (Section 10), Tableau comparison (Section 11), and risks list (Section 12) to reflect both additions.
