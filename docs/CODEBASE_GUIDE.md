# ARE (Agentic Research Engine): codebase guide

This guide describes the app as it is in October 2026: what runs, where the code lives, and how the parts connect.
It replaces the v2 guide, which described an infinite Rust canvas and a LangGraph orchestrator as the core. Both
are still in the repository, but nothing in the app uses them (see §7).

- Rules for agents and contributors: `AGENTS.md` (trust boundaries, approvals).
- Decisions and their reasons: `docs/DECISIONS.md` (DECISION-001 … 025).
- Work in progress: `implementation_plan.md`.
- UI rules: `docs/DESIGN.md`.

---

## 1. What ARE is

ARE takes a question, a dataset or a published method to a result that is verified and reproducible, on the
user's own machine. It is for researchers in any field, for data analysts and for AI developers.

Four principles run through the code:

- **Local first.** Data, runs, models and reports stay in `data/` on the user's machine. Models run locally where
  they can (sentence-transformers, Ollama). The `agy` agent, used for research and writing code, sees papers and
  public pages only, never the user's data.
- **Every result can be traced.** A pipeline is a graph of nodes. Each node's output is cached under a key built
  from its type, settings and inputs, and the Activity drawer shows every run step by step. Reports cite the
  datasets and methods behind each result.
- **Trust is stated, not assumed.** Pack tools, paper blocks and methods from papers carry a trust level:
  `reproduced` (matches the paper's numbers), `tested` (passes golden tests), `failed`, or `untested`. The level is
  shown on the node and in reports.
- **No fake output.** When something cannot be done, the app says so instead of filling the gap. Examples: the
  embedding fallback is labelled as word overlap, a report never invents findings, and a result the finder cannot
  confirm is marked unconfirmed.

---

## 2. How the parts fit

```
apps/desktop (React 19 + TypeScript, Vite :1420)
   │  fetch /api/*  (mutating calls carry X-ARE-Client)
   ▼
services/orchestrator/api.py  (FastAPI :8000) ── includes the routers below
   ├─ services/data      datasets (DuckDB + Parquet), queries, sheets, dashboards
   ├─ services/flow      pipeline engine and nodes, Ask agent, Canvas assistant
   ├─ services/intake    papers: resolve, read, Method Card, web research, Find online
   ├─ services/blocks    paper repositories → built images → verified blocks
   ├─ services/packs     domain packs: tools, runtimes, templates, golden tests, methods from papers
   ├─ services/embeddings  workspace map (local embeddings, LanceDB, UMAP)
   ├─ services/reports   reports from a pipeline run or a dashboard (templates, charts, exports)
   ├─ services/orchestrator/knowledge.py  plugins' knowledge banks; webapp.py  the built app at / and the tunnel gate
   ├─ services/objects   research objects: properties with provenance, links, actions by type matching, connectors
   ├─ services/registry  sharing blocks: signed bundles, an index, installs that rebuild and verify here
   └─ services/sandbox   container tier (Podman or Docker) that runs every untrusted tool
```

Shared types: `packages/types/src/*.ts` and their Python twins in `services/common/are_types/*.py`.
Plugin manifests are validated by `packages/plugin-sdk/validator.py`.

**Models.** `services/flow/llm.py` and `services/intake/llm.py` pick a backend in order:
- Claude, when an API key is set;
- agy, the Antigravity CLI, which the Canvas assistant and methods tries first;
- Ollama, or the local LLM router.

The backend each answer came from is recorded and shown.

---

## 3. The app, page by page

The sidebar (`components/nav/navItems.ts`) groups the pages; `App.tsx` mounts them. Ctrl K opens the command
palette (`components/shell/CommandPalette.tsx`), which lists the pages, recent items and templates, and accepts a
question for Ask.

| Page | What the user does | Frontend | Backend |
|---|---|---|---|
| **Home** | Ask a question about their data; open suggestions and recent work; see the Activity drawer of runs | `components/home/` | `services/flow/agent.py` (`/api/ask`), `services/orchestrator/home_api.py` (`/api/home/recent`, `/api/activity`) |
| **Canvas** | Build, run and save pipelines; describe a change to the assistant; drop a paper to turn its analysis into a pipeline; save templates; make a report; export a Python script | `components/flow/` | `services/flow/{engine,api,assist,export}.py` (`/api/flow`, `/api/assist`) |
| **Data** | Import files, URLs and databases; profile columns; find datasets online | `components/data-sources/`, `components/find/` | `services/data/` (`/api/datasets`, `/api/query`), `services/intake/finder.py` (`/api/find`) |
| **Grid** | Browse a dataset as a spreadsheet; generate formulas | `components/grid/` | `/api/query`, `services/orchestrator/formula_gen` (`/api/agent/formula_gen`) |
| **Authoring** | Build charts by dragging fields onto shelves (bar, line, area, scatter, pie, histogram, box plot, heatmap, KPI, table, map); search fields; save sheets | `components/bi-studio/BIAuthoringCanvas.tsx`, `components/authoring/` | `services/data/sheets.py`, `workbook_api.py` |
| **Dashboards** | Pin sheets and notes to a grid; drag to move and resize; click a bar, slice or row to filter the other widgets; make a report of the board | `components/dashboard/` | `workbook_api.py`, `services/reports/dashboard_report.py` (`/api/reports`) |
| **Globe** | Layers of datasets and pipeline outputs with coordinates; a time slider; a legend; select an area and save it as a dataset | `components/bi-studio/GlobeVisualization.tsx` | `/api/query`, `/api/flow/geo-outputs` |
| **Investigate** | The things you study as objects: properties that say where they came from (with history), links, the blocks, tools and connectors that can run on them; lenses: properties, graph, table, timeline, globe (MapLibre + deck.gl), scan (NiiVue), molecule (Mol*) | `components/objects/` | `services/objects/` (`/api/objects`), `services/flow/nodes_eo.py` (satellite scenes; index and change over a site) |
| **Library** | Add papers (arXiv, DOI, URL, PDF); read the Method Card; build the paper's code; wrap it as a verified block, check it further (L2, domain shift, spot-check), publish and install shared blocks; find papers online; read the references of plugins' knowledge banks | `components/library/` | `services/intake/` (`/api/intake`), `services/blocks/` (`/api/blocks`), `services/registry/` (`/api/registry`), `services/orchestrator/knowledge.py` (`/api/knowledge`) |
| **Map** | See datasets, papers, pipelines and plugin references placed by how alike they are; follow links to the most similar items; leave items out | `components/map/` | `services/embeddings/workspace_map.py` (`/api/map`) |
| **Packs** | Browse domain tools and their trust levels; run golden tests; tailor a tool; install third-party packs; turn a method in a paper into a tool | `components/packs/` | `services/packs/` (`/api/packs`, `/api/templates`, `/api/methods`) |
| **Plugins** | Install or remove v2 plugins (zip, GitHub, folder) | `components/plugins/PluginManager.tsx` | `/api/plugins/*` in `services/orchestrator/api.py`, `plugin_install.py` |

The status bar (`components/shell/StatusBar.tsx`) shows:
- the container engine that runs tools;
- the model backends in use;
- the work in progress;
- the theme switch (light, dark, or system).

It also opens Activity.

---

## 4. Backend, service by service

### 4.1 Data: `services/data/`
- `catalog.py`: the dataset catalog (SQLite metadata; one Parquet file per dataset in `data/datasets/<id>/`).
- `ingest.py`: imports CSV, TSV, Excel, JSON, JSONL, GeoJSON, Parquet, SQLite, DuckDB and URLs; profiles columns.
- `engine.py`: DuckDB connections and `parquet_source()`, the only way SQL reads a dataset.
- `query.py`, `expr.py`: visual queries and calculated fields, compiled to SQL. The SQL is returned with every result.
- `sheets.py`, `workbook_api.py`: sheets (a query plus a chart mark) and dashboards.
- `samples.py`: the three sample datasets, labelled as samples.

### 4.2 Pipelines: `services/flow/`
- `core.py`: `@node` registration, `NodeSpec`, `Port`, `Param`, `Artifact` (table, chart, report, text, json,
  model, files), and `Ctx`, which nodes receive.
- `engine.py`: runs a graph in dependency order, caches each node's outputs in `data/flow/cache/<key>/`,
  supports cancelling, and keeps recent runs for Activity.
- Nodes:
  - `nodes_table.py`: sources, filter, join, aggregate, SQL, pivot and the rest;
  - `nodes_analysis.py`: statistics and models;
  - `nodes_more.py`: AI prompt, chart and the report node;
  - `nodes_sim.py`: fitted simulation;
  - `nodes_blocks.py`: paper blocks;
  - `nodes_tools.py`: pack tools, including methods from papers.
- `agent.py`, `ask_api.py`: Ask (DECISION-014). It plans a pipeline from the question, runs it, repairs it from
  real errors, then explains the answer with caveats.
- `assist.py`, `assist_api.py`: the Canvas assistant (DECISION-021, 023). It edits the open pipeline and test-runs
  it. For a dropped paper it uses existing nodes first, then writes the missing steps as tools that the user
  approves and that are placed and connected.
- `export.py`: a standalone Python script that re-runs a pipeline.

### 4.3 Papers: `services/intake/`
- `resolver.py`, `query.py`, `pdf.py`, `latex.py`: find a paper and read its text (arXiv LaTeX when available).
- `method_card.py`, `llm.py`: the Method Card (task, data, method, metrics, each with a quoted source).
- `research.py`: read-only web research for gaps in the card. Only allowed sites, public addresses, and redirects
  checked by hand (`fetch_restricted`).
- `finder.py`, `find_api.py`: Find online (DECISION-024). agy searches; ARE opens each result itself to confirm
  the quote and file link, and asks the server for the file's type and size. Nothing downloads until the user asks.
- `agy.py`: `AgyRunner`, the single way agy is called (schema in, JSON out, timeout).
- `repo_scan.py`, `links.py`, `jobs.py`: repository discovery and intake jobs (`data/intake/`).

### 4.4 Blocks: `services/blocks/`
A paper's repository is built in the sandbox (`jobs.py`), wrapped with a manifest (`wrap.py`), checked against the
paper's reported numbers (`verify.py`), and registered (`registry.py`) as a canvas node with its trust level
(DECISION-015).

### 4.5 Packs: `services/packs/`
- `packs/<id>/` holds the shipped packs: `core`, `medical`, `psychology`, and `methods` (My methods). Each pack has:
  - `pack.json`;
  - `tools/<tool>/tool.json` and `main.py` (or R), on the `are_io` contract;
  - golden tests in `tests/<case>/case.json`;
  - `runtimes/` and `templates/`.
- `registry.py` loads shipped packs, installed packs (`data/packs/installed/`) and variants
  (`data/packs/variants/`). The variants are tailored copies and approved methods.
- `tools.py` runs tools in the sandbox and runs golden tests. `runtimes.py` builds the pack images.
- `tailor.py` makes agent-changed copies of a tool. `install.py` installs third-party packs, checked by
  `validate_pack_folder`.
- `methods.py`: methods from papers (DECISION-022). It extracts the method with verified quotes, writes the code,
  tests it against the paper's examples, and reviews it equation by equation. The user approves the result.
- `user_templates.py`: pipelines saved as templates with fill-in inputs.

### 4.6 Workspace map: `services/embeddings/`
The similarity layout from v2, reconnected as a lens on the workspace (DECISION-025).
- `workspace_map.py` describes each item in text:
  - a dataset by its name, description, tags, columns and sample values;
  - a paper by its title, abstract and task;
  - a pipeline by its steps and the data it reads.
- `embed.py` embeds that text with the local `all-MiniLM-L6-v2` model. It never downloads the model; without it,
  the word-overlap fallback is named on the page.
- `store.py` caches vectors in LanceDB (`data/lancedb`, namespace `workspace_map`). A vector is redone only when its
  item's text changes.
- `project.py` places items with UMAP, or PCA for fewer than three items. The Map page then scales the layout and pushes overlapping
  cards apart (`layout()` in `components/map/MapPage.tsx`).
- Links join items above the threshold the user sets. Each link names its shared words, ranked by: words in either
  title first, then words both texts use often, then words rare in the workspace.
- `toggle.py` is the global switch. Left-out items keep no vector (`data/map/skipped.json`).
- `script_indexer.py` (the `/api/scripts/*` endpoints) is older and has no UI.

### 4.7 Reports: `services/reports/`
- `pipeline_report.py` builds a report from a pipeline and its run: the Canvas's last run while it is current,
  or the Ask session's run. Without such a run, it runs the pipeline now, from cache, and says so. A report has:
  - **Data:** each dataset node's rows, columns, origin and tags.
  - **Methods:** every node in run order, with the settings it ran with and how it ran. For pack tools and paper
    blocks it adds the trust level and references.
  - **Results:** the answer nodes, or else the pipeline's last nodes. Tables show their first rows.
  - **Sources:** numbered by `citation_tracker.py` and cited in each section.
  - **Appendix:** code from SQL and Python nodes.
- An Ask answer becomes the summary. It is labelled as written by the agent.
- `charts.py` draws chart outputs with matplotlib from the chart's own rows (Okabe-Ito colours).
- `render.py` renders Jinja2 templates in a sandboxed environment. The templates are:
  - **built in:** `templates/full.md.j2` and `brief.md.j2`;
  - **from plugins:** the `report_templates` of installed plugins. The v2 placeholders still work:
    `executive_summary`, `methodology`, `findings_table`, `source_citations`, `appendix_sources`,
    `risk_overlay_image`.
- `render.py` also keeps the v2 `ReportGenerator` (`render_report`, `export_to_html`) working on the new renderer,
  without the old fixed EIA text.
- `export.py` turns the Markdown into:
  - HTML, with charts embedded. Raw HTML is not passed through. Print it to get a PDF.
  - Word (python-docx), with real headings, tables and images.
- Markdown with charts downloads as a zip.
- `api.py` provides the routes: `/api/reports/templates`; `POST /api/reports` (from `graph` and `run_id`, or from
  `ask_session`); `/api/reports/{id}`; `/view` (a sandboxed page with a strict CSP); and
  `/download?format=md|html|docx`.
- Stored in `data/reports/<id>/`.

### 4.8 Sandbox: `services/sandbox/` (changes need approval, AGENTS.md §2)
`container/` runs builds and tools in rootless Podman (preferred) or Docker (`ARE_CONTAINER_ENGINE`):
- no network at run time;
- read-only inputs;
- resource limits;
- a policy check before each run (`policy.py`).

Every pack tool, paper block and method from a paper runs here, never on the host.

---

## 5. Data on disk (`data/`, gitignored)

| Folder | Holds |
|---|---|
| `data/datasets/` | catalog database and one Parquet per dataset |
| `data/flow/` | saved pipelines (`pipelines/`), node cache (`cache/`, pruned to `ARE_FLOW_CACHE_GB`, default 5) |
| `data/intake/`, `data/find/` | paper intake jobs, Find online searches |
| `data/blocks/`, `data/sandbox/` | builds, wrapped blocks, sandbox work folders |
| `data/packs/` | runtime images' sources, tool jobs, methods jobs, variants, installed packs |
| `data/lancedb/`, `data/map/` | map vectors; map switch and left-out items |
| `data/reports/` | reports: `report.md`, `meta.json`, `charts/`, exports |

---

## 6. Trust and safety

- `AGENTS.md` is binding. Changes to `services/sandbox/` or `packages/plugin-sdk/` are proposed as a diff and wait
  for approval.
- Mutating API calls need the `X-ARE-Client` header. Browsers send a CORS preflight for it, so other web pages
  cannot drive the local server.
- Code written by an agent (tailored tools, missing steps, methods from papers) runs only in the sandbox. It is
  only placed on the canvas after the user approves it.
- Web research by agy is read-only. Fetches by the host are limited to allowed sites and public addresses.
- Report templates run in Jinja2's sandbox. Report pages are shown in a sandboxed frame with a strict content
  policy.

---

## 7. Status

### Live (wired into the app, tested)
Everything in §3 and §4:
- Home with Ask and Activity;
- Canvas with the assistant, dropped papers, templates and reports;
- Data, Grid, Authoring, Dashboards and Globe;
- Library: intake, builds and blocks;
- Find online;
- Packs: tools, golden tests, tailoring, third-party install and methods from papers;
- Map;
- Reports;
- Plugins: install and remove.

### Built but not connected
| Code | What it is | State |
|---|---|---|
| `apps/canvas-engine/` (Rust/Wasm), `components/canvas-host/CanvasHost.tsx` | v2 infinite canvas | compiles and has tests; not mounted. React Flow is the canvas. |
| `services/orchestrator/graph/` | v2 LangGraph orchestrator | replaced by the Ask agent and the Canvas assistant; only `tests/test_agent_orchestrator.py` uses it |
| `services/transcription/` | Whisper transcription, diarization, theme coding | has tests; no API or UI |
| `services/superset/`, `components/superset/SupersetPanel.tsx` | Apache Superset embedding | the guest-token endpoint exists; the panel stays unmounted on purpose: it needs a running Superset server, and Dashboards cover the same ground |
| `services/embeddings/script_indexer.py` | semantic search over the older `script_library/` | `/api/scripts/*` endpoints, no UI; the command palette finds pack tools instead (by name, description and tags, from `/api/packs`) |

### Planned (see `implementation_plan.md`)
- AI fine-tuning methods actually run (they are written with a device warning and stay untested, DECISION-022).
- The rest of the roadmap: implementation_plan.md §21 (intake accuracy, two pilot builds, stronger block checks,
  research objects and lenses, registry sharing, sector plugins).

---

## 8. Running and checking

```bash
./run.ps1                 # backend :8000 + frontend :1420  (./run.sh on macOS/Linux)
python -m uvicorn services.orchestrator.api:app --host 127.0.0.1 --port 8000   # backend only, from the repo root
```

Checks:
- Frontend (`apps/desktop/`):
  - `npm run typecheck`. Plain `npx tsc --noEmit` checks nothing.
  - `npm run lint`
  - `npm run build`
- Backend: `python -m pytest tests services`, run from the repo root. CI does not run these. The
  `test_lancedb_vector_store` errors are pre-existing.
- Python lint: `ruff check services/<svc>/`.
- Canvas engine (unused, see §7): `cargo test` and `cargo clippy` in `apps/canvas-engine/`.

Optional parts:
- **Map:** sentence-transformers with `all-MiniLM-L6-v2` in the Hugging Face cache. Without it the map uses word
  overlap and says so.
- **Reports:** matplotlib, python-docx and markdown-it-py.
- **Sandbox:** Podman or Docker.
- **agy:** the Antigravity CLI.

---

## 9. Extending ARE

**A canvas node.** Add a function with `@node(...)` to one of `services/flow/nodes_*.py`. Declare its ports and
params; it returns `{port: Artifact}`. The engine, cache, Activity, reports and the node palette pick it up.

**A pack tool.** Create `packs/<pack>/tools/<id>/` containing:
- `tool.json` (inputs, outputs, params, references, runtime);
- `main.py` on the `are_io` contract;
- at least one golden test in `tests/<case>/case.json`.

Run the tests from the Packs page. The trust level follows from the results.

**A report template.** Put a Jinja2 Markdown file in `services/reports/templates/`. Name it in its first line with
`{# label: … #}`. It can use `title`, `summary`, `caveats`, `datasets`, `steps`, `results` and `citations`, and the
`md` filter and `md_table()` for any text that comes from data. A plugin can ship templates through
`report_templates` in its `plugin.json`.

**A page.** Add the page to `AppPage` and `NAV_GROUPS` in `components/nav/navItems.ts`, then mount it in
`App.tsx`. Start it with `PageHeader`, and use the tokens and components in `docs/DESIGN.md`.

**A decision.** Record it in `docs/DECISIONS.md` and the plan in `implementation_plan.md` before a change that
spans modules.
