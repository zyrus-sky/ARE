# ARE — Agentic Research Engine

A spatial, agentic workspace for research — an infinite canvas where dropped-in research material (datasets, documents, audio, images) is automatically embedded and positioned by semantic similarity, so that spatial layout on the canvas is itself a finding, not decoration.

## Architecture & Documentation

- **Complete Technical Manual & Codebase Guide:** [`docs/CODEBASE_GUIDE.md`](docs/CODEBASE_GUIDE.md) — Exhaustive directory/file catalog, feature status matrix (working vs mock vs planned), UI layout, and developer maintenance guide.
- **Canonical Architecture Spec:** [`docs/ARE_architecture.md`](docs/ARE_architecture.md) (or [`docs/ARE_architecture_v2.md`](docs/ARE_architecture_v2.md)).
- **Build Tasklist & Progress Log:** [`docs/ARE_build_tasklist.md`](docs/ARE_build_tasklist.md).
- **Architecture Decisions:** [`docs/DECISIONS.md`](docs/DECISIONS.md).

## Quick Start

### Prerequisites

- **Rust** (stable) with `wasm32-unknown-unknown` target
- **Node.js** 20+ with pnpm
- **Python** 3.11+

### Development

```bash
# Start the orchestrator API (http://127.0.0.1:8000) and the web UI (http://localhost:1420)
./run.sh            # or .\run.ps1 on Windows

# Or manually, from the repo root:
python -m uvicorn services.orchestrator.api:app --host 127.0.0.1 --port 8000
cd apps/desktop && npm install && npm run dev
```

The app currently runs as a web app (Vite + FastAPI). The Tauri shell (`apps/desktop/src-tauri/`) has not been created yet, so `pnpm tauri dev` does not work.

Optional environment variables for paper intake (Library page): `ANTHROPIC_API_KEY` (Claude Method Card extraction), `LLM_MODEL` (Ollama model for local extraction; otherwise the largest installed chat model is used), `GITHUB_TOKEN` (raises GitHub's API limit from 60 to 5000 calls/hour), `HF_TOKEN`, `S2_API_KEY`, `ARE_INTAKE_LLM=auto|claude|agy|local|off` (`agy` = Antigravity CLI with your own login; model via `ARE_INTAKE_AGY_MODEL`, default `gemini-3.8-flash-medium`), `ARE_INTAKE_RESEARCH=auto|off` (web research for missing code/weights/data with agy; run `python tools/agy_allow_research.py` once to allow agy to read the research sites).

Sandboxed builds of paper code ("Build in sandbox" on the Library page) need a running container engine: Podman (preferred; `podman machine start`) or Docker Desktop. Choose with `ARE_CONTAINER_ENGINE=auto|podman|docker`. Set `ARE_SKIP_CONTAINER_TESTS=1` to skip the tests that start real containers.

Data and canvas: datasets are stored as Parquet under `data/datasets/` and pipeline outputs are cached under `data/flow/` (`ARE_FLOW_DIR`; cache size cap `ARE_FLOW_CACHE_GB`, default 5). Upload and URL import limits: `ARE_MAX_UPLOAD_MB` (default 2048), `ARE_MAX_URL_MB` (default 1024). The canvas "LLM prompt" node and Home's Ask box use the same backend order as paper intake (Claude, agy, Ollama); suggested analyses run without any model. Voice questions are transcribed locally with faster-whisper (`ARE_ASR_MODEL`, default `base`, downloaded on first use).

### Tests

```bash
python -m pytest tests services
```

### Where this is going

See [`implementation_plan.md`](implementation_plan.md): ARE v3 turns research papers into runnable, verified blocks and adds a research-objects layer (globe, scans, molecules). P0 (plugin installer hardening, shared types), P1 (paper intake: Readiness Report + Method Card, Library page) and P2 (sandboxed container builds with an allowlisting proxy) are implemented, as are F1–F3 of the functionality pass: a dataset catalog on DuckDB, Authoring/Dashboards/Globe on real queries, and a 42-node pipeline canvas with cached runs and script export, and Home's Ask (questions become canvas pipelines that run, repair themselves and are answered from their outputs). A built paper can be wrapped as a verified **paper block** (Library → "Wrap as block") and used as a Canvas node on your own files. **Packs** (nav → Packs) add verified domain tools and pretrained models; the medical pack has survival, diagnostic accuracy, Table 1, meta-analysis, DICOM/NIfTI, TotalSegmentator, TorchXRayVision, BiomedCLIP and clinical NLP, in Python and in R (metafor, survival). The psychology pack has scale scoring, reliability, EFA, CFA, measurement invariance, mediation, mixed models and power analysis, in R (psych, lavaan, lme4, pwr). Any pack tool can be **tailored** (Packs → a tool → "Tailor…"). The agent writes a changed copy, ARE tests it in the sandbox against the original's golden tests, and you approve the diff before it is installed. Packs can also be added from a GitHub link or a ZIP; they are checked first, and their tools run only in the sandbox. **Templates** (Home or the Canvas toolbar) are ready-made pipelines: fill in the inputs and run. The Canvas **Assistant** (toolbar → Assistant) builds and changes the open pipeline from a description (agy first). It test-runs what it can, shows its progress step by step, places nodes one at a time and can undo. Drop a paper's PDF or link on the Canvas to build its analysis from its methods, or to use its code as a block. Any pipeline can be saved as your own template (toolbar → bookmark icon). A paper that describes a method without code (a formula, an algorithm, a physical model, a fine-tuning method) can be **implemented as a node**. Drop it on the Canvas, use "Implement its method" on a Library paper, or use My methods on the Packs page. agy writes the code from the paper's equations. ARE checks it in the sandbox against results the paper reports (quotes verified), cases that follow from the equations, and properties that always hold. You review each equation next to its code before it is installed. Fine-tuning methods are written but not tested, with a warning that this computer may not handle them. When a dropped paper's analysis has steps no node can do, ARE builds the rest from existing nodes. It then implements those steps automatically (after checking that no node already does them). Once you approve each new node, it is placed in the pipeline and connected. **Find online** (Data page, Library, or the Canvas palette tab) has agy search the web for datasets or papers. ARE confirms each result on its source page, and for data files asks the server for their type and size, before listing it. Nothing downloads until you choose: add a dataset to ARE, download it, or drag it onto the Canvas; open a paper in the Library or drag it onto the Canvas. Simulation nodes fit to real data (synthetic tables, series futures, spread of posts, vegetation scenarios). The **Map** page places your datasets, papers and pipelines by how alike they are (a local embedding model) and names the words each link shares. **Report** (Canvas toolbar, or on an Ask answer) writes up a pipeline's run: data, every step and its settings, results with charts, and cited sources, as Word, HTML or Markdown. A guide to the code as it is today: [`docs/CODEBASE_GUIDE.md`](docs/CODEBASE_GUIDE.md).

## Project Structure

See [Architecture Doc §8](docs/ARE_architecture_v2.md) for the full layout.

| Directory | Description |
|---|---|
| `apps/desktop/` | Tauri shell + React+TS+Tailwind frontend |
| `apps/canvas-engine/` | Rust+wgpu infinite canvas, compiled to Wasm |
| `services/` | Python backend services (orchestrator, data, flow, intake, blocks, embeddings, transcription, reports, sandbox) |
| `plugins/` | Installed sector plugins |
| `packages/` | Shared code (TS types, plugin SDK) |
| `telemetry/` | OpenTelemetry configuration |
| `tests/` | e2e, canvas, plugin-schema, sandbox-security test suites |

## License

Apache 2.0 — see [LICENSE](LICENSE).
