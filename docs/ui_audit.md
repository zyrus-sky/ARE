# UI audit: mock data, fake behaviour, missing wiring (2026-10-01)

Method: every file in `apps/desktop/src` was profiled for backend calls (`fetch`, WebSocket, Tauri `invoke`), hardcoded
literal arrays, and simulation patterns (`setTimeout`, `Math.random`, canned results). Each finding below was then read
in context. Line numbers are as of this date.

**Summary:**
- Only four areas talk to the backend: Library, Plugins, the Agent console and the Grid.
- Five pages run entirely on hardcoded data: BI Studio home, Globe, Authoring, Dashboard and Data Sources.
- Several buttons pretend to do work: they wait on a timer, then show a canned result.
- The canvas "Run" button reaches a real executor that knows 5 node types. The palette offers 93, so most pipelines fail with "Unknown node type".

## A. Fake behaviour: shows results that never happened (highest priority)

| Where | What it does |
|---|---|
| `App.tsx:186-215` `handleRunAnalysis` | "Run Descriptive Analysis (Sandbox)" waits on a timer, then returns the same canned findings for any node: 42,800 rows, 12 columns, "Canopy variance high (std: 0.18)". It also updates telemetry with an invented 48 ms sandbox run. |
| `App.tsx:248-296, 357-397` | The "simulation" tool flow is scripted: it shows a hardcoded R diff (`filter_iqr`), then a hardcoded result ("Outlier noise reduced by 94%"). |
| `pipeline/nodes/GenericNode.tsx:437-450` | The audio transcription widget waits 600 ms, then shows a hardcoded JFK quote at "97.5%" confidence. A real transcription service exists in `services/transcription/` but isn't used. |
| `pipeline/InlineDataViewer.tsx:36-51` | With no data it generates random rows (`Math.random`) and displays them as the node's output. |
| `pipeline/EarthMapViewer.tsx:80-91` | With no data it plots random latitude/longitude points. |
| `canvas-host/CanvasHost.tsx:95-110` | The canvas starts with demo nodes such as "canopy_microclimate.R · E2B Sandbox · diff ready", which no run produced. |
| `dashboard/AnalysisDashboard.tsx:96` | "Refresh" is a 600 ms spinner; nothing is reloaded. |
| `panels/TelemetryDrawer.tsx` | Shows the counters `App.tsx` invents (sandbox durations, steps), not the real traces in `telemetry/`. |

## B. Hardcoded demo data presented as real

| Page | Source |
|---|---|
| BI Studio home | `bi-studio/BIStudio.tsx:23-120`: recommended prompts, "recent reports" (Regional Sales Overview $72.4M, Churn Risk Matrix…) and pipeline steps are constants. |
| Globe | `bi-studio/GlobeVisualization.tsx:28-75`: four fixed point sets (enterprise, environmental, financial, social). |
| Authoring | `bi-studio/BIAuthoringCanvas.tsx:45-67`: `MOCK_PIPELINE_DATA` and `DIMENSIONS`. |
| Dashboard | `dashboard/DashboardStore.ts:42-552`: four preset dashboards (enterprise, clinical, social trends, stock market) with 71 literal figures. |
| Data Sources | `data-sources/DataSourceStore.ts:26-132`: seven "connected" sources (clinical interviews, NASA Landsat, …) with no backend calls; the credentials UI connects to nothing. |
| Social panel | `social/SocialMediaPanel.tsx:17-86`: invented posts. |
| Backend | `services/orchestrator/api.py` `DATASET_REGISTRY`: three tiny synthetic CSVs (1–3 KB) plus a "pipeline" dataset with no file and a hardcoded row count of 12. |

## C. Broken or half-wired

- **Most canvas nodes can't run.** `pipeline/NodeRegistry.ts:82-1355` defines 93 built-in nodes, but the executor (`services/orchestrator/pipeline/runner.py:74-103`) only handles `source`, `transform`, `sandbox`, `lancedb` and `superset`. Everything else returns "Unknown node type".
- `pipeline/PipelineEditor.tsx:269`: `TODO: wire NodeParamEditor floating panel`.
- The Superset panel needs an Apache Superset server, which isn't bundled.
- Library: the "Verifying" and "Ready" stages are labelled "coming in P3". That's honest, but paper blocks can't run on user data yet.

## D. Missing features (against the plan and the original goals)

| Missing | Plan phase |
|---|---|
| Paper blocks run on your data: adapters, format converters, verification against the paper's numbers | P3 |
| Built blocks appear as canvas nodes with typed ports, trust badges and output previews | P4 |
| Real data in: upload or connect files, folders, databases, APIs and satellite catalogues (the Data page is fake today) | P4/P5 |
| Research Objects layer, and a globe/Investigate page on real objects; medical viewers (NiiVue, Mol*) | P5 |
| Reports generated from real run logs; method map; multiverse runs | P7 |
| Sector plugins (medical, EIA with satellite data, space, social media, product sourcing). Only the plugin installer exists. | not yet planned |
| Local model manager (which local models exist, what they can do) | not yet planned |

## Proposed honesty pass (before P3)

1. **Remove every fake action in A.** Each one either calls the real service (transcription, sandbox analysis via `/api/v1/orchestrator`, real telemetry spans) or is disabled with a clear "not available yet" label. No timer-based results.
2. **Demo data:** keep one clearly labelled "Sample workspace", off by default, loaded through the same backend dataset API as real data. Pages without data show an empty state ("Add a dataset" / "Find a paper") instead of invented numbers.
3. **Wire real data:** the Data page lists and uploads through `/api/data`. Globe, Dashboard and Authoring read the selected dataset from the backend.
4. **Canvas palette:** show which nodes can actually run (those with an executor handler). Hide the others behind a "preview" filter (decision D7) until they are implemented or replaced by paper blocks.
