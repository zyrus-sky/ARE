# ARE — Agentic Research Engine

A research workspace that runs on your own computer. Bring datasets and papers; ARE turns questions into analysis
pipelines you can inspect and rerun, turns papers into runnable code checked in a sandbox, and keeps everything
traceable to its source.

> **Status: alpha.** ARE is a single-user app for your own machine. It has no accounts or logins: anyone who can
> reach its API can read files on your computer by their path, install plugins and use your model accounts. It
> listens on 127.0.0.1 only; do not expose it on a network. For remote use, see
> [`docs/remote-access.md`](docs/remote-access.md) (a Cloudflare Tunnel behind a password).

## What it does

- **Data:** upload files or connect folders, URLs and databases; datasets are stored as Parquet and queried with
  DuckDB. Sheets, dashboards and a globe view work on real queries.
- **Ask:** a question about your data becomes a pipeline on the Canvas that runs, repairs itself and answers from
  its outputs, with caveats and charts.
- **Canvas:** a node-based pipeline editor (statistics, simulation, geospatial, earth observation, LLM steps) with
  cached runs, script export and an assistant that builds or changes the pipeline from a description.
- **Library:** paper intake with a readiness report (code, weights, data) and a method card. A paper's code can be
  built in a container sandbox and wrapped as a verified block; a paper without code can have its method
  implemented as a node, checked against results the paper reports.
- **Packs:** verified domain tools (medical, psychology) in Python and R, each with golden tests; any tool can be
  tailored by the agent and is reinstalled only after you approve the diff.
- **Find online, Map, Reports:** search the web for datasets and papers (each result confirmed on its source page),
  a map of your workspace by similarity, and reports of a pipeline's run as Word, HTML or Markdown.
- **Research objects:** sites, documents and scans with history, links and actions, for example NDVI and its change
  over a site from Sentinel-2, draped over the globe.

## Quick start

Requirements: **Python 3.11** and **Node.js 20+**.

```bash
./run.sh --check      # report what is installed and what is missing (run.ps1 on Windows takes the same options)
./run.sh --install    # install the missing Python and npm packages
./run.sh              # start the backend (127.0.0.1:8000) and the app (http://localhost:1420)
```

Or by hand, from the repo root:

```bash
python -m uvicorn services.orchestrator.api:app --host 127.0.0.1 --port 8000
cd apps/desktop && npm install && npm run dev
```

ARE runs in the browser today; there is no installer or desktop shell yet.

### Optional parts

The core (data, Canvas, dashboards, suggested analyses) needs nothing else. The rest uses what you have:

| Feature | Needs |
|---|---|
| Ask, Canvas assistant, method cards, implementing methods, Find online | a model: `ANTHROPIC_API_KEY` (Claude), the [Antigravity CLI](https://antigravity.google) signed in (`agy`), or a local [Ollama](https://ollama.com) model; tried in that order (`ARE_INTAKE_LLM=auto\|claude\|agy\|local\|off`) |
| Building paper code, pack tools (Python and R), paper blocks | a container engine: Podman (`podman machine start`) or Docker Desktop (`ARE_CONTAINER_ENGINE=auto\|podman\|docker`); each pack's runtime image is built on first use |
| Earth observation nodes | `rasterio` and `pystac-client` (in `services/orchestrator/requirements.txt`) and internet access to Earth Search |
| Workspace map | the `all-MiniLM-L6-v2` sentence-transformers model (downloaded on first use) |
| Voice questions | faster-whisper (`ARE_ASR_MODEL`, default `base`, downloaded on first use) |
| Paper intake at volume | `GITHUB_TOKEN`, `HF_TOKEN`, `S2_API_KEY` raise the APIs' rate limits |

Storage: datasets in `data/datasets/`, pipeline outputs cached in `data/flow/` (`ARE_FLOW_DIR`, cap
`ARE_FLOW_CACHE_GB`, default 5). Upload and URL limits: `ARE_MAX_UPLOAD_MB` (2048), `ARE_MAX_URL_MB` (1024).

## Tests

```bash
python -m pytest tests services                  # set ARE_SKIP_CONTAINER_TESTS=1 without a container engine
cd apps/desktop && npm run typecheck && npm run lint
cd apps/canvas-engine && cargo test
```

## Documentation

- [`docs/CODEBASE_GUIDE.md`](docs/CODEBASE_GUIDE.md): the code as it is today, folder by folder
- [`implementation_plan.md`](implementation_plan.md): what is being built next
- [`docs/DECISIONS.md`](docs/DECISIONS.md): architecture decisions
- [`docs/DESIGN.md`](docs/DESIGN.md): UI design rules
- [`AGENTS.md`](AGENTS.md): rules for coding agents working on this repo (trust boundaries, approvals)
- [`docs/ARE_architecture.md`](docs/ARE_architecture.md): the original specification

## Project structure

| Directory | Contents |
|---|---|
| `apps/desktop/` | React + TypeScript app (Vite) |
| `apps/canvas-engine/` | Rust/Wasm infinite canvas (experimental, not used by the app yet) |
| `services/` | Python backend: orchestrator (FastAPI), data, flow, intake, blocks, packs, objects, embeddings, reports, transcription, sandbox |
| `packs/` | Domain packs: tools, runtimes, templates, golden tests |
| `packages/` | Shared types (TypeScript ↔ Python) and the plugin SDK |
| `plugins/` | Installed plugins |
| `tests/` | Python test suites |
| `tools/` | Pilot and maintenance scripts |

## License

Apache 2.0, see [LICENSE](LICENSE).
