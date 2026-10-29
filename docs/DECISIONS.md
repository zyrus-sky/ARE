# Architecture Decisions

Decisions that deviate from or extend `ARE_architecture.md` (the canonical spec; `ARE_architecture_v2.md` was an identical copy and is now a pointer). Each entry
should include the date, context, decision, and rationale.

---

## DECISION-001: Canvas rendering path — Rust+wgpu (not tldraw)

**Date:** 2026-09-12  
**Context:** Section 1.1 of the architecture doc presents two paths: tldraw (DOM-based, fast to build) vs. Rust+wgpu (GPU-based, matches Figma's architecture). The embedding-driven node cloud is ARE's core differentiator and must scale to thousands of live-repositioning nodes.  
**Decision:** Go with Rust+wgpu→Wasm+WebGPU (WebGL2 fallback), building from scratch using `xiaoiver/infinite-canvas-tutorial` and `wcanvas` as references.  
**Rationale:** tldraw renders shapes as DOM/CSS elements, which will hit reflow/layout-thrashing costs at the scale ARE needs for embedding-driven node clouds. The Rust+wgpu path also avoids the tldraw production license requirement. The tradeoff is higher build cost for built-in editing primitives (selection, snapping, shape editing) — these will need to be built manually.  
**Ref:** ARE_architecture_v2.md §1, §1.1

---

## DECISION-002: Package manager — pnpm

**Date:** 2026-09-12  
**Context:** npm was available; pnpm was not installed.  
**Decision:** Install and use pnpm for the monorepo.  
**Rationale:** pnpm's workspace support and disk efficiency are a better fit for a monorepo with multiple packages (desktop app, shared types, plugin SDK).  
**Ref:** User preference + monorepo best practice

---

## DECISION-003: Python environment strategy — single root venv initially

**Date:** 2026-09-12  
**Context:** Architecture doc doesn't prescribe single vs. per-service venvs.  
**Decision:** Start with per-service `requirements.txt` files but a single development venv at root for Phase 0-1 (services are stubs). Revisit when services have conflicting dependencies.  
**Rationale:** Simpler dev setup during early phases; per-service isolation becomes important when services run as independent sidecars in later phases.

---

## DECISION-004: Offline Embedding Fallback via Environment Variable

**Date:** 2026-09-12  
**Context:** `SentenceTransformer('all-MiniLM-L6-v2')` requires contacting Hugging Face on first load. In CI, air-gapped environments, or offline developer sessions, test suites and initial ingestion stall attempting network calls.  
**Decision:** Support `ARE_OFFLINE_EMBEDDINGS="1"` environment flag across `services/embeddings/embed.py` that generates deterministic, normalized 384-d vectors from sha256 text hashes. When the flag is absent and weights are cached/available, standard PyTorch/HuggingFace inference runs.  
**Rationale:** Preserves LanceDB cosine nearest-neighbor search, UMAP clustering, and edge generation testing without external network dependencies, ensuring fast deterministic CI test runs.  
**Ref:** `tests/test_embeddings_service.py`, `tests/e2e/test_full_core_loop.py`

---

## DECISION-005: Multi-Layer Diff Approval Human-in-the-Loop Gate

**Date:** 2026-09-12  
**Context:** Section 4B step 3 and Section 12 state that agent-proposed script modifications must always be diff-and-confirmed and never executed on the host.  
**Decision:** Enforce diff approval at two levels: (1) In `services/orchestrator/graph/engine.py` the LangGraph state machine halts at the `diff_evaluator` node and sets `diff_approved: False`, refusing transition to `sandbox_executor` without an explicit approval event; (2) In `AgentConsole.tsx` and `CanvasHost.tsx`, the UI renders a dedicated Diff Approval Card with syntax-highlighted additions/deletions.  
**Rationale:** Prevents prompt injections or agent reasoning errors from running unverified code in the sandbox without human sign-off.  
**Ref:** `services/orchestrator/graph/engine.py`, `tests/test_agent_orchestrator.py`, `AgentConsole.tsx`


---

## DECISION-006: v3 core — Paper-to-Block Engine + Research Objects

**Date:** 2026-09-30  
**Context:** A node-graph analysis canvas overlaps heavily with KNIME (mature, free, extensible, already has LLM/agent features). Competing on generic nodes is not a defensible position.  
**Decision:** ARE's core becomes turning published methods into runnable, typed, verified blocks (arXiv/DOI/PDF/repo/HF model → Readiness Report → Method Card → sandboxed build → verification → registry), with a Foundry-style Research Objects layer (globe, scans, molecules, entity graph) where blocks appear as actions on objects. The v2 similarity layout becomes one lens; the pipeline editor becomes "view source".  
**Rationale:** Capabilities come from the literature rather than being hand-built per sector, which is the only realistic way to serve "every sector"; incumbents' curated-node model cannot do this.  
**Ref:** `implementation_plan.md`, ARE_architecture.md §0.1

---

## DECISION-007: Method Card extraction — Claude by default, local optional, quotes verified mechanically

**Date:** 2026-09-30  
**Context:** Plan decision D5. Reading a whole paper plus repo accurately needs a strong long-context model; some users need offline/local operation.  
**Decision:** `services/intake/llm.py` uses the Anthropic SDK (`claude-opus-5-5`, structured JSON output, `fallbacks: "default"` for classifier declines) when credentials exist; otherwise the orchestrator's `LLMRouter` (vLLM / llama.cpp / Ollama / Gemini); `ARE_INTAKE_LLM=auto|claude|local|off`. Only public paper/README/code text is sent, never user data. Every extracted value must carry a quote that is found verbatim (whitespace/hyphenation-tolerant) in the source; otherwise it is demoted to `unverified_value`. Without any LLM, a static Method Card (entry points, CLI parameters, framework, README-stated hardware) is still produced.  
**Rationale:** Makes LLM misreadings (plan gap G12) visible instead of silent, and keeps the feature usable offline.  
**Ref:** `services/intake/method_card.py`, `tests/intake/test_intake.py`

---

## DECISION-008: Intake runs on the host but never executes repository code

**Date:** 2026-09-30  
**Context:** Resolving a paper (S1) needs network access to arXiv, Crossref, Semantic Scholar, Hugging Face and GitHub, and must finish in about a minute.  
**Decision:** Resolution lives in the orchestrator process (not a sandbox tier), fetches only text/JSON/PDF with size caps and timeouts, parses Python with `ast` only, and never imports, installs or runs anything from a repository. Optional `GITHUB_TOKEN`, `HF_TOKEN`, `S2_API_KEY` are sent only to their own hosts. Repos are pinned to a commit SHA. Building and running a repo is deferred to the planned container tier (P2), which needs separate approval.  
**Rationale:** Keeps the trust boundary where CONTRIBUTING.md puts it: untrusted code only ever runs inside a sandbox tier.  
**Ref:** `services/intake/resolver.py`, `services/intake/repo_scan.py`

---

## DECISION-009: Defaults adopted for implementation_plan.md open decisions

**Date:** 2026-09-30  
**Context:** The plan listed open decisions D1–D7; the user approved the plan with its recommendations.  
**Decision:** D1 macOS runs paper blocks CPU-only in v3. D3 object store: SQLite for objects/links (LanceDB stays the only vector store). D4 globe: MapLibre GL globe + deck.gl first, CesiumJS only if 3D terrain becomes a requirement. D5 see DECISION-007. D6 registry is local-only until P6. D7 the existing 93 generic nodes become a hidden, searchable core library. D2 (build-phase network allowlist for the container tier) was approved on 2026-09-30, see DECISION-010.  
**Ref:** `implementation_plan.md` §10

---

## DECISION-010: Container tier for paper blocks — internal network + allowlisting proxy (P2)

**Date:** 2026-09-30  
**Context:** Plan decision D2. Building a paper's repository needs its dependencies and weights from the internet, which CONTRIBUTING.md §2 forbids for sandbox tiers without explicit approval. The user approved the allowlist and asked for P2 to be applied directly (not only as a diff).  
**Decision:** Docker-compatible engine (Docker Desktop here; Podman works through the same CLI). Build containers sit on an `--internal` network; a per-build proxy container is their only exit and enforces the allowlist in `services/sandbox/container/policy.py` (`BUILD_ALLOWLIST` + hosts named in the Readiness Report), rejecting IP literals, non-80/443 ports and hosts resolving to private/link-local addresses, and logging every request. Build containers drop all Linux capabilities. Images are produced by `docker commit` after the repo's dependencies install; repository Dockerfiles are not used (they would bypass the proxy). Automatic repairs only edit ARE's copy of the requirements or switch base images. Weights are downloaded inside the container without any tokens and scanned with a stdlib pickle-opcode scanner; a dangerous global blocks the image. Run containers have no network, a read-only root, no capabilities, run as `nobody` with resource limits and only `/in`/`/out` mounted. Builds are serialized.  
**Rationale:** Enforcement comes from network topology, not from trusting pip or the repo to honour proxy settings: anything that ignores the proxy has no route, and external DNS does not resolve (verified by `tests/sandbox-security/test_container_tier.py`, including a malicious `setup.py` that tries to phone home).  
**Residual risks:** container escapes via kernel bugs (gVisor/`runsc` is the hardening option on Linux); allowlisted hosts (e.g. GitHub, Hugging Face) can themselves host malicious content, which is why run-phase isolation does not rely on the build being clean.  
**Ref:** `services/sandbox/container/`, `services/blocks/`, ARE_architecture.md §7.4

---

## DECISION-011: Antigravity CLI (agy) as the Method Card extractor; arXiv LaTeX as the paper text

**Date:** 2026-10-01  
**Context:** The Anthropic SDK is not installed and the local model (gemma on a 4 GB GPU) was too slow and too small for whole papers. The user asked to use their Antigravity CLI (`agy`) instead, run directly on the host (not through the sandbox proxy), and to extract text and maths from papers as exactly as possible.  
**Decision:** `ARE_INTAKE_LLM=auto` tries Claude, then agy, then Ollama, then the LLMRouter (`agy` selects it explicitly). Each extraction runs `agy` headless in a fresh temporary workspace outside any repository, containing only a workspace agent (`are-card-reader`), the JSON schema and the paper PDF. The agent's `tools` allowlist is read-only (`read_file`, `view_file`, `grep_search`, `list_dir`, `finish`), with `commandExecutionPolicy: off`, `excludeDefaultComponents: true` and no subagents. Sources go on stdin as one stream-json message; the answer is the `structured_output` of `--json-schema`. agy is never run with `--dangerously-skip-permissions` (the user rejected it), so anything that needs approval is refused in headless mode. For arXiv papers the resolver also downloads the author-uploaded LaTeX e-print, parses it in memory (size, member and depth caps; nothing extracted or executed) and sends the flattened LaTeX instead of PDF-extracted text. Quotes are verified against PDF pages, then the LaTeX source.  
**Rationale:** Exact wording and equations come from the LaTeX, so no OCR model is needed for arXiv papers. Mechanical quote verification keeps the backend's output honest whichever model runs. First live run (MedSAM, gemini-3.8-flash-medium): 19 of 19 quotes verified, 113 s.  
**Web research (S1b, approved by the user 2026-10-01):** when the Readiness Report has gaps, a second agent (`are-web-research`: `search_web`, `read_url_content`, `finish` only) looks for code, weights and example data under a hard budget in the prompt (≤3 searches, ≤4 pages; unbudgeted, one probe used ~393K input tokens, budgeted ~50–80K). agy's only permission file is global, so `read_url(<domain>)` allow rules for the 40 `RESEARCH_DOMAINS` were added to `~/.gemini/antigravity-cli/settings.json` (backup `settings.json.bak-before-are`; `tools/agy_allow_research.py` re-applies them). Findings are untrusted:
- The host re-fetches each cited page itself. It only fetches `RESEARCH_DOMAINS` over https, follows redirects by hand and checks every hop, and refuses IP literals and hosts that resolve to non-public addresses, so findings cannot steer requests to local services.
- A finding counts as verified only when its quote and its link are both on that page. When the cited page is the paper itself, the paper text the resolver already holds is used instead of a download.
- Findings are shown as suggestions. They never change the verdict or reach a build; "Use this repository" starts a new intake from the URL.
- In the first live run, agy cited the arXiv abstract page for a quote that is only in the paper's PDF. The check flagged it, which is why own-paper sources were added.

**Residual risks:** papers, public repository files and uploaded PDFs are sent to Google through the user's agy login (the project is not marked private; set `ARE_INTAKE_LLM=local` for unpublished papers, and `ARE_INTAKE_RESEARCH=off` to skip web research). The `read_url` allow rules also apply to the user's own agy sessions.  
**Ref:** `services/intake/agy.py`, `services/intake/llm.py` (`AgyExtractor`), `services/intake/research.py`, `services/intake/latex.py`, `tests/intake/test_agy_extractor.py`, `tests/intake/test_research.py`, `tests/intake/test_latex.py`

---

## DECISION-012: Podman is the preferred container engine

**Date:** 2026-10-01  
**Context:** Docker Desktop's WSL VM crashed mid-build ("VSOCK broken pipe"), then would not restart because of stale socket files in `%LOCALAPPDATA%\Docker\run`. The user chose to install Podman 5.8.3 (winget `RedHat.Podman`, from github.com/podman-container-tools/podman, which `containers/podman` redirects to).  
**Decision:** `services/sandbox/container/runtime.py` picks the engine: `ARE_DOCKER` (explicit CLI path), else `ARE_CONTAINER_ENGINE=podman|docker`, else the first running engine with Podman tried first. Image names are fully qualified (`docker.io/library/…`) because Podman has no default registry. GPU builds on Podman are opt-in (`ARE_CONTAINER_GPU=1`) once the NVIDIA Container Toolkit's CDI spec is set up in the Podman machine. The isolation flags and network topology of DECISION-010 are unchanged and are re-verified by `tests/sandbox-security/test_container_tier.py` on whichever engine is active (all pass on Podman 5.8.3: rootless, cgroup v2 with memory/pids delegated, netavark). Podman-specific details:
- Rootless containers default to user-mode networking ("pasta"), which cannot join a bridge afterwards, and Podman's default bridge has DNS off. So the proxy is created on a dedicated egress bridge `are-egress-net` (DNS on) plus `are-build-net`. Build containers stay on `are-build-net` only, where external names still do not resolve.
- Run containers get `--read-only-tmpfs=false`, because Podman otherwise adds writable tmpfs on `/run` and `/var/tmp`.
- Podman always mounts two read-only paths: an empty `/run/.containerenv`, and `/run/secrets` from the machine's default `mounts.conf` (public Red Hat subscription config and CA certificates, no credentials). An empty `/etc/containers/mounts.conf` inside the machine removes the latter; that step is optional and not applied.  
**Rationale:** Podman is daemonless and rootless by default: root inside a build container maps to an unprivileged user in the VM, which adds a layer below the capability drop. It has no desktop backend services to crash, and its CLI is Docker-compatible, so the sandbox code barely changes. gVisor (`runsc`) inside the Podman machine remains the next hardening step for the run phase. Microsoft's WSL containers (`wslc`) were considered but are a preview without documented internal networks, capability controls or `commit`.  
**Ref:** `services/sandbox/container/runtime.py`, `services/sandbox/container/builder.py`

## DECISION-013: One data engine (DuckDB over Parquet) behind the Data page, Authoring, Dashboards, Globe and Canvas

**Date:** 2026-10-01  
**Context:** The UI audit (`docs/ui_audit.md`) found that the Data page, Grid, Authoring, Dashboards, Globe and the pipeline canvas ran on hardcoded arrays, `setTimeout` animations and a backend that returned invented rows. The user asked for every page to be full stack, at or above the level of KNIME-class tools (implementation_plan.md §12, F1–F3).  
**Decision:**
- **Storage.** Every dataset, whatever its source (upload, local file, folder, URL, SQLite/DuckDB table), is materialised once to `data/datasets/<id>/data.parquet` and recorded in a SQLite catalog with its profile, source and version time. Refresh re-imports from the source. Queries run in an in-process DuckDB with extension auto-install and auto-load off.
- **No raw SQL from the UI.** The UI sends a structured `QuerySpec` (select, filters, group by, aggregates, sort, limit, calculated fields). Calculated fields use a small expression language parsed with Python's `ast` and compiled to SQL with quoted identifiers and literals and a function whitelist. Mutating requests need the `X-ARE-Client` header, which forces a CORS preflight. The one raw-SQL surface is the canvas `sql_query` node: its inputs are loaded as tables first, then `enable_external_access` is switched off, and DDL/file keywords are rejected.
- **Authoring** compiles a `SheetSpec` (shelves with aggregation per field) to a `QuerySpec` server-side and picks the mark (Show Me). Sheets and dashboards live in the catalog database; dashboard widgets are saved sheets on a 12-column grid with global filters.
- **Canvas** (`services/flow/`): the backend node registry (42 nodes, typed ports and parameter schemas) is the only node catalog; the UI builds every form from it. Tables pass between nodes as Parquet files. Each node's output is cached under sha256(type, parameters with defaults, input keys, source dataset version), so a re-run recomputes only changed nodes and their descendants; save/export nodes are never cached. Runs can target one node and be cancelled; a failed node skips its descendants. Export writes a Python script that re-runs the same graph through `services.flow.engine` and includes the SQL each node issued.
- The old canvas (93 placeholder node types, scripted analysis/simulation flows, random-data viewers) and the mock data endpoints were removed (decision D7 is superseded: unimplemented nodes are deleted, not hidden).  
**Rationale:** DuckDB on Parquet gives columnar speed (a 1M-row group-by runs in well under 2 s in `tests/data/test_datasets.py`) without a server, and one engine means a chart, a dashboard widget and a canvas node over the same data agree by construction. Content-addressed caching is what makes iterative pipeline editing fast, as in KNIME, but without KNIME's manual node reset.  
**Ref:** `services/data/`, `services/flow/`, `apps/desktop/src/components/{data-sources,authoring,bi-studio,dashboard,flow,viz}/`

## DECISION-014: Ask plans canvas graphs; the LangGraph orchestrator is retired from the UI

**Date:** 2026-10-01  
**Context:** Home's "Generate" button played a scripted animation, and the Agent Console drove a LangGraph orchestrator whose plan was rule-based and whose script "diff" was a hardcoded example. F4 (implementation_plan.md §12) asks for a real agent.  
**Decision:** A question becomes a graph of F3 catalog nodes (`services/flow/agent.py`). The model (Claude → agy → Ollama) sees the node catalog and the dataset schemas only. It returns nodes, edges, parameters and one reason per node, and never code. The host checks the graph (node types, parameter types and options, port compatibility, required inputs, cycles; save/export/URL/transcription nodes are not offered), runs it on the flow engine, and on failure sends back the engine's errors with the columns each failing node actually received, at most twice. A final call writes the answer from the answer nodes' outputs (rounded, with the source row counts) and lists only caveats the evidence shows. Suggestions are deterministic templates over dataset profiles, so they work with no model at all. Sessions persist in `data/flow/ask/` and open on the Canvas with their run. Voice input is transcribed locally with faster-whisper (`ARE_ASR_MODEL`, default `base`). The `/api/v1/orchestrator/*`, `/api/nodes/plan` and old `/api/pipeline/*` routes and the old pipeline runner were removed. `services/orchestrator/graph/` remains only as a dependency of `formula_gen` and its tests. The Superset guest-token endpoint no longer returns a mock token.  
**Rationale:** Constraining the model to typed catalog nodes makes every plan inspectable, editable and reproducible on the Canvas, and the engine's own errors are a better repair signal than self-critique. In a live test (agy, gemini-3.8-flash-medium) a two-part question about returns and volatility was planned in 48 s, ran in 0.2 s, and was answered with the correct figures.  
**Ref:** `services/flow/agent.py`, `services/flow/ask_api.py`, `services/orchestrator/home_api.py`, `apps/desktop/src/components/home/`

## DECISION-015: Paper blocks are an adapter file run in the unchanged run sandbox

**Date:** 2026-10-01
**Context:** P3/P4 need a built repository to become a node that runs on the user's data. Options: bake an adapter into each image (rebuild on every edit), extend the sandbox with block-specific mounts (needs approval and widens the security surface), or keep the image and the sandbox as they are and ship the adapter as data.
**Decision:** A block is the built image plus `are_block.py`. ARE runs `python /in/.are/are_block.py` through the existing `run_in_block` (no network, read-only root, `/in` read-only, `/out` writable), staging the adapter, `params.json` and the inputs under `/in`. File layout per port: tables as `<port>.parquet` and `.csv`, file types as a folder `<port>/`, JSON as `<port>.json` (`services/blocks/adapter.py`). The model writes the adapter from the Method Card and the real repository (tree, README, entry files, weights listing, packages, all read inside the sandbox). The host checks it, then verifies it: L0 runs a synthetic input of each declared type and checks the outputs are not degenerate; L1 runs the repository's own example from the image and passes only against a shipped expected output. Failures go back to the model with the sandbox output, at most twice. Registered blocks live in `data/blocks/registry/<id>/`. They appear on the Canvas as "Paper blocks" nodes with typed ports (new `files` port type with a data type), parameters with evidence, and a trust badge. The cache key includes the adapter hash and the image. A hand edit marks the block "modified" until it is verified again.
**Rationale:** Editing an adapter takes seconds and never touches an image or the sandbox code. The run policy that already passes the security tests applies unchanged. The first real block, Segment Anything (arXiv 2304.02643), was wrapped by agy in one attempt. The adapter calls the repo's own `SamAutomaticMaskGenerator`, exposes five parameters with `file:line` evidence, and outputs instance label maps plus a per-object table. L0 passed in 210 s and L1 ran on the repo's `dog.jpg`. On the Canvas, folder → SAM → statistics took 63 s on CPU and produced 29 objects.
**Ref:** `services/blocks/{adapter,verify,wrap,registry}.py`, `services/flow/nodes_blocks.py`, `apps/desktop/src/components/library/BlocksPanel.tsx`

## DECISION-016: Domain packs: sandboxed tools on ARE-owned runtimes, trusted by golden tests

**Date:** 2026-10-02
**Context:** The user asked for a library of verified Python/R tools and domain packs (tools, instructions, data and fine-tuned models) that the agent can use and adapt, starting with a medical pack (implementation_plan.md §13).
**Decision:**
- A pack is a folder (`packs/<id>/`) with `pack.json`, runtimes, tools, templates, a playbook and knowledge files.
- **Tools** are scripts with typed ports and parameters. They run with the paper-block adapter contract in the unchanged run sandbox, on a runtime image named in their manifest.
- **Runtimes** are ARE-owned images: a requirements list, the model files and a `main.py` that names what the smoke test must import.
  - They are built by the existing hardened builder; a subclass replaces only `fetch_source` (allowlisting proxy, CPU torch, pickle scan and smoke import all still apply).
  - Model files are downloaded on the host from their official source with sha256 recorded, and are never executed there. This is needed because the weight fetcher inside the sandbox accepts weight extensions only, while models also need tokenizers, configs and zipped weights.
- **Trust** comes from golden tests whose expected values are independent of the tool:
  - published results: the Freireich remission trial (log-rank 16.79), Shrout & Fleiss ICCs, metafor's BCG meta-analysis;
  - independent calculations: statsmodels' Cox model and Wilson intervals, explicit DeLong components;
  - for models, the authors' own reference outputs (TotalSegmentator's example segmentation, BiomedCLIP's example images).

  A tool's trust is "tested" only for the exact tool and runtime version that passed.
- Every tool is a Canvas node in its pack's category. Ask sees only tools whose runtime is built, and gets the playbook of the pack a question is about.
- Templates are ready-made graphs with declared inputs.
- Gated models (MedGemma, BiomedParse) are listed but never fetched, because ARE never passes tokens into a sandbox.

Three things are not done here; each is a change at a trust boundary and goes to approval:
- installing third-party packs from a zip or GitHub: done in DECISION-018 (validator approved and applied 2026-10-04);
- an R runtime (the builder installs pip packages only);
- a writable `/dev/shm` in the run sandbox on Podman (Python multiprocessing, which nnU-Net/TotalSegmentator needs). Approved and applied 2026-10-02 as a bounded `noexec` tmpfs; TotalSegmentator now passes its reference-Dice test.

**Rationale:** Running pack code in the run sandbox means a third-party or agent-modified tool can never reach the network or the host. Building runtimes through the same builder keeps one hardened path for every image. Golden tests with known answers are what "full proof and verified" can mean in practice, and the first real run caught three tool bugs (pingouin 0.7 labels, a lifelines attribute, split sub-word entities) before any user saw them.
**Ref:** `services/packs/`, `services/flow/nodes_tools.py`, `packs/medical/`, `packs/core/`, `apps/desktop/src/components/packs/`

## DECISION-017: Simulation is fitted to real data and reports its own fidelity

**Date:** 2026-10-02
**Context:** The user asked for simulation inferred from real-world data (social media, satellite) rather than parameters typed in (§14).
**Decision:** New Canvas nodes each learn from a real table or series and report how well they reproduce real data:
- **Fit distributions:** maximum likelihood with AIC ranking. It feeds Monte Carlo through a new optional input.
- **Synthetic copy of a table:** a Gaussian copula with empirical marginals, plus fidelity (KS, total variation, correlation error) and privacy (exact copies, distance to the closest real row versus real rows' own distances).
- **Simulated futures of a series:** damped-trend exponential smoothing or a residual block bootstrap, with a backtest on held-out data and an optional shock.
- **Spread of posts:** an exponential-kernel Hawkes process fitted by maximum likelihood, simulated by Ogata thinning with an intervention on the branching ratio, and checked with the time-rescaling theorem.
- **Vegetation-index scenarios:** harmonic regression with a trend per region, with drought and degradation scenarios and a holdout RMSE.

**Rationale:** A simulator that cannot show it reproduces observed data is a guess. Each node's tests generate data from known parameters and require the fit to recover them; for example the Hawkes test recovers a branching ratio of 0.6 within 0.08 and passes the time-rescaling check.
**Ref:** `services/flow/nodes_sim.py`, `tests/flow/test_sim.py`

## DECISION-018: Agent-tailored tools and third-party packs are installed only after a check and the user's approval

**Date:** 2026-10-02
**Context:** The user asked that the agent can use and modify a pack's verified Python files for a task, and that packs can be added from a GitHub link or a zip (§13).
**Decision:**
- **Tailoring** (`services/packs/tailor.py`):
  - The model (Claude → agy → Ollama) writes a changed copy of a tool: a new id, manifest and complete code. It also names which of the original's golden test cases must still pass, and why the others no longer apply.
  - On the host the code is only parsed. Its imports are checked in the run sandbox on the original's runtime image, then the kept test cases run there; failures go back to the model, at most twice.
  - The job then waits for review with the diff, the test results and the trust the copy would get. Approving installs exactly the tested files under `data/packs/variants/`. The copy is a separate Canvas node marked "tailored from …"; the original is never changed.
  - Ask can suggest tailoring when a pack tool nearly fits; the suggestion opens the same review.
- **Third-party packs** (`services/packs/install.py`):
  - The ZIP and GitHub paths reuse the plugin installer's archive guards (traversal, symlinks, zip bombs, size limits).
  - The pack is checked by `validate_pack_folder` in `packages/plugin-sdk/validator.py`, and then by ARE's own manifest models, before anything is copied. The check requires: requirements that are package names only; model files only from huggingface.co (pinned revision), github.com or zenodo.org (pinned sha256); Python tools; no binaries or symlinks.
  - Third-party packs are installed under `data/packs/installed/`, cannot take a shipped pack's id, and their tools start untested.
  - Their playbook reaches Ask only after the user turns it on.
  - The validator function was proposed as `docs/proposals/2026-10-02-plugin-sdk-pack-validator.diff` and applied on 2026-10-04 with the user's approval.

**Rationale:** Both paths put code the user did not write into ARE. Running it only in the run sandbox bounds the harm; the tests and the user's review of the diff bound the errors. The first live tailoring (Kaplan-Meier plus restricted mean survival time) passed the Freireich golden test on its first attempt. Its RMST matched lifelines' independent implementation exactly (17.909 and 8.667 weeks at τ = 23).
**Ref:** `services/packs/{tailor,install}.py`, `apps/desktop/src/components/packs/{TailorDialog,AddPackPanel}.tsx`, `tests/packs/test_{tailor,install}.py`

## DECISION-019: A paper block must agree with the authors' own example; it may never invent a prompt

**Date:** 2026-10-02
**Context:** The first MedSAM2 wrap passed L0 and "ran" on the repository's six CT-lesion examples, so it was registered as smoke. Measured against the ground-truth masks inside those examples, its Dice was 0.000. The cause: the inputs carry no RECIST prompt, and the adapter quietly prompted with a box over the middle half of the image.
**Decision:**
- **The adapter contract** forbids making up information the method needs (prompts, annotations, labels, spacing). The adapter prints `NEEDS: <what>` and exits with code 3. A mode that takes prompts from ground truth may exist only as an explicit parameter that says so, never as the default.
- **L0 (synthetic input):** a declared `NEEDS` makes L0 "skipped", not failed, because synthetic data cannot carry a prompt. The block must then show that it works on the authors' example (L1).
- **L1 (the authors' example):**
  - runs with the example's own parameters;
  - can measure Dice against ground truth shipped with the example (an array inside the input files, or mask files), computed in the sandbox on the block's image;
  - a mean Dice of 0.5 or more earns "example" trust. This floor means "segments what the authors' data says is there"; it is not the paper's score, which is reported next to it;
  - detections are matched one-to-one to the authors' annotated boxes at IoU 0.4; precision and recall must both reach 0.5;
  - an output that contradicts the authors' expected output or ground truth makes the block unverified, and the wrap does not register it.
- **Volume inputs** may be NIfTI, MHA/NRRD or the repository's own array format; the adapter converts.
- **Offline loading:** weights load from their local folder, never by hub name. A backbone that the architecture would download only to be overwritten (torchvision `weights_backbone`) is built without weights.

**Rationale:** "It ran" is not evidence that a method works; the authors' own data with its ground truth is the cheapest strong evidence available. A block that silently substitutes a made-up prompt looks verified and gives wrong answers, which is worse than a block that refuses to run.
**Ref:** `services/blocks/{adapter,verify,wrap}.py`, `tests/blocks/test_wrap.py`

## DECISION-020: R tools run on R runtimes built through the same sandbox, and are checked like Python tools

**Date:** 2026-10-04
**Context:** The user asked for verified R files as well as Python ones. Fields like psychology work mainly in R (psych, lavaan, lme4), and the reference implementations of several medical methods are R packages (metafor, survival).
**Decision:**
- **Builder** (approved proposals `2026-10-04-builder-r-runtimes.diff` and `-r-cdn-and-scan.diff`): R runtimes take a separate build path.
  - Base image `rocker/r-ver:4.6.1`, with CRAN binaries from Posit Package Manager at a pinned snapshot date.
  - The same build container and allowlisting proxy, with R-only hosts (Package Manager and its download CDN, CRAN).
  - An offline load check, the pickle scan on a networkless Python image, and an `Rscript` smoke test.
- **Packs:**
  - a runtime declares `language: r`, its packages and the snapshot date;
  - an R tool runs `Rscript main.R` under the same adapter contract, with an `are_io.R` helper and the same `ERROR:` convention;
  - shared helpers and tool hashes are filtered by language, so adding R helpers left the Python tools' tests valid.
- **Model text** (lme4 formulas, lavaan syntax) is checked before R parses it: only names, operators and a short list of functions; a call such as `system()` is refused.
- **Golden tests** use published results or independent computations:
  - metafor's BCG values;
  - the Freireich trial;
  - the lavaan tutorial (Holzinger-Swineford CFA and invariance);
  - Bates et al. 2015 (sleepstudy);
  - Cohen's power tables, recomputed with statsmodels;
  - closed-form α;
  - data simulated from known parameters for ω, EFA and mediation.

**Rationale:** The reference implementation is the strongest check of a method. Running R through the same hardened path keeps one trust boundary for every runtime. The first live build found two problems the scripted tests could not: a CDN redirect and a scan that never ran. Both were fixed and are now covered by tests.
**Ref:** `services/sandbox/container/builder.py` (`_build_r_once`), `services/packs/{model,runtimes,registry,tools}.py`, `packs/medical/runtimes/r-stats/`, `packs/psychology/`

## DECISION-021: A Canvas assistant that edits the open pipeline, builds papers' analyses, and saves user templates
**Context:** The user asked to type a prompt or drop a paper on the Canvas and get a pipeline, to have an assistant to work with, to see real progress while it builds, to save the result as a template, and to use agy.
**Decision:** `services/flow/assist.py` (`/api/assist`) holds a conversation per canvas.
- **Each message** carries the current graph and its last run.
- **The model** is called with `llm.complete(prefer="agy")`: agy first, then Claude and Ollama as fallbacks. It returns a reply and, for a change, the complete updated plan with the ids of kept nodes unchanged.
- **The host checks the plan** with Ask's `check()`:
  - extended to keep canvas ids and to allow every node type, since the user applies the result;
  - kept nodes keep any label or setting the model did not repeat;
  - an unset dataset or folder is a note, not an error.
- **Test runs:** when every node is a built-in node that is safe and quick, the host test-runs the pipeline and repairs it from the engine's errors (at most twice). Pack tools, paper blocks, model calls and nodes with side effects are only checked.
- **Each turn records its stages** with timings: paper, planning, fix, check, test run, the test run counting nodes done of total. The Canvas shows them as steps. Planning shows elapsed time and a moving bar, never a percentage.
- **The Canvas applies a change** node by node, with Undo for the latest change.
- **Papers:** dropping a PDF or a paper link, or attaching a Library paper, starts or reuses a Library intake. Intake now keeps the source text it read (`IntakeStore.paper_text`; links are re-resolved for older jobs). The assistant then plans the paper's analysis on the user's data and lists the steps no node can do. "Use its code as a block" opens the intake in the Library.
- **User templates** (`services/packs/user_templates.py`, `/api/templates` POST, `/infer`, DELETE) live in `data/packs/templates/` as `my.<name>`. They use the pack template model and readiness check, with inputs proposed from the graph.

**Rationale:** One planner, checker and repair loop serves both Ask and the Canvas, so plans stay inspectable and reproducible. Each change is a diff the user sees and can undo.
- In live runs with agy (gemini-3.8-flash-medium):
  - a build took 38 s;
  - a follow-up change took 59 s and kept every id;
  - a question took 23 s.
- The lme4 paper (arXiv 1406.5823) was read from its LaTeX in 9 s and planned in 37 s. The plan had the paper's two mixed models on the sleep data, using the psychology pack, plus its Figure 1 chart. It listed profile confidence intervals, the fixed-effects covariance matrix and likelihood-ratio tests as gaps.

**Data sent:** the same as Ask (DECISION-014): the catalog, the canvas graph, and dataset schemas with a few example values. With a paper, the paper's text goes too. Rows are never sent.
**Ref:** `services/flow/{assist,assist_api,agent,llm}.py`, `services/intake/jobs.py`, `services/packs/{user_templates,api}.py`, `apps/desktop/src/components/flow/{AssistPanel,PaperDropDialog,SaveTemplateDialog,assistApi,FlowEditor}.tsx`, `components/ui/Stepper.tsx`, `tests/flow/test_assist.py`, `tests/packs/test_user_templates.py`

## DECISION-022: Methods described in papers become tools, checked against the paper and reviewed equation by equation
**Context:** Many papers describe a method without releasing code: a formula, an estimator, a physical model, a way to fine-tune a network. The Library needs code, and the Canvas assistant can only connect existing nodes. The user asked to turn such methods into nodes. Formulas, algorithms and physics come first, with tests. AI fine-tuning methods are included but not tested, with a warning that the device may not handle them.
**Decision:** `services/packs/methods.py` (`/api/methods`) reuses the tailoring loop (§13), starting from a paper instead of a tool.
- **Describe:** the model (agy first) receives the text Library intake read. It returns one method:
  - its kind (formula, algorithm, physics, ml_training);
  - its equations as LaTeX copied from the paper;
  - its inputs, parameters, outputs and assumptions;
  - test cases with answers known without running it.
- **Check the test cases on the host:**
  - a case "from the paper" must quote the paper verbatim, found with intake's tolerant matcher with LaTeX commands ignored;
  - its expected numbers must appear in that quote, allowing for the decimals written and for percentages;
  - otherwise it is dropped (no quote) or kept as an ordinary check (numbers not in the quote);
  - fine-tuning methods get no tests.
- **Write:** the model writes a pack tool (manifest, `main.py` on the `are_io` contract, an equation-to-code map; each mapped snippet is checked to be in the code). Tools run on another pack's runtime, a new cross-pack reference `<pack>/<runtime>`:
  - formulas, algorithms and physics on `medical/medical-core` (numpy, SciPy, statsmodels, scikit-learn);
  - fine-tuning on `medical/clinical-nlp` (PyTorch, Transformers, bundled small models).

  No download is needed for either.
- **Test:** imports are checked in the run sandbox, then the cases run there. Failures go back to the model at most twice. It may drop a case only by showing its expectation is wrong; the review shows that.
- **Trust:**
  - **Reproduced** when every check passes and one is a paper result with a verified quote (`case.json` keeps `reproduces`, so a later re-test keeps the level);
  - **Tested** when they pass without one;
  - **Failed** when a check fails;
  - **Untested** when nothing could be checked: fine-tuning methods, which carry a warning about memory and the CPU-only sandbox.
- **Review:** each equation beside its code, every check with its source and quote, the dropped cases with reasons, the code and the warnings. Approving installs into the **My methods** pack (`packs/methods/`, tools in `data/packs/variants/methods/`).
- **Entry points:**
  - a third choice when a paper is dropped on the Canvas;
  - "Implement as a node" on the assistant's gaps;
  - My methods on the Packs page;
  - "Implement its method" on a Library paper.
- **Also changed:** intake now recognises old-style arXiv ids (`physics/0508025`), and user templates live under the registry's data folder.

**Rationale:** Without the authors' code, the strongest evidence is a result the paper itself reports. Checking the quote and its numbers mechanically stops the model from inventing that evidence. A test whose "expected" values only repeat its inputs does not count either. Below that, cases derived from the equations and invariants are useful but weaker, so the trust labels say which evidence a tool has.

In live runs with agy (gemini-3.8-flash-medium) and the Podman sandbox:
- **SIR model** (Harko et al., arXiv 1403.2160):
  - read in 8 s, described in 49 s, written in 56 s;
  - 5 of 5 checks passed in 21 s on the first attempt, with all five equations found in the code;
  - installed as a node, it ran in the sandbox in 5 s and matched an independent high-precision integration to four decimals.
- **h-index** (Hirsch, arXiv physics/0508025): 8 of 8 hand-derived checks passed after one repair. Two bugs found on the way were fixed: old-style arXiv ids, and empty test tables.
- **LoRA** (arXiv 2106.09685):
  - written as a fine-tuning tool for the clinical-nlp runtime (a `LoRALinear` layer over frozen weights, all four equations mapped);
  - not run, Untested, with the warning.
- None of the three papers reports a worked example with reproducible numbers, so none earned Reproduced. The Reproduced path is covered by the tests.

**Ref:** `services/packs/{methods,registry,tools,api}.py`, `services/flow/{assist,nodes_tools}.py`, `services/intake/{query,resolver}.py`, `packs/methods/`, `apps/desktop/src/components/packs/MethodDialog.tsx`, `components/flow/{PaperDropDialog,AssistPanel,FlowEditor}.tsx`, `tests/packs/test_methods.py`

## DECISION-023: A dropped paper uses existing nodes first; its missing steps become nodes that are placed for you
**Context:** The user asked that a dropped paper first be built from existing nodes, that only the steps no node can do be implemented, and that the new nodes then be placed and connected in the pipeline.
**Decision:**
- **Gap jobs start automatically:** a paper turn whose plan has gaps starts one method job per gap, at most four (`Turn.gap_jobs`). Each job's focus names the step and describes the pipeline: its nodes and the columns of its data. The instruction is to take that data and settings, such as model formulas, directly, not intermediate results that no node produces.
- **Catalog check first:** method jobs see the node catalog before writing anything. When an existing node or pack tool already does the step, the job stops as "covered" and names it.
- **Your approval stays:** every new node is still reviewed and approved by the user.
- **Placement:** when a gap's node is installed, or found to be covered, the Canvas panel sends a follow-up turn to insert it and connect it. The message lists what each input expects, with the rule to connect only where the data fits, otherwise add the nodes that produce it or leave the input unconnected. `Turn.for_job` makes sure this happens once. The Canvas fetches the catalog again for node types installed after it opened. Placement uses the usual step-by-step animation and Undo.
- **Lenient expectations:** test expectations are accepted in the shapes models write: a list of rows, one row, or no output name when the method has one output. A dropped test's reason now shows what it gave.

**Rationale:** The first live run showed why the pipeline context matters. Without it, the likelihood-ratio tool took a table of fitted deviances that no node produces, and was wired to raw data. With it, both tools take the data table plus the model formulas and connect directly.

In the final live run, the lme4 paper (arXiv 1406.5823) was dropped on an empty canvas with the sleep data.
- The assistant built the data, the Figure 1 chart and both mixed models from the Psychology pack.
- Two missing steps were implemented and passed their checks: profile likelihood intervals, and the variance-covariance matrix.
- After the user approved the profile tool, it was placed and connected to the dataset with the paper's formula.
- It ran in 8.8 s. Its intervals for the intercept (237.681 to 265.130), Days (7.359 to 13.576) and σ (22.898 to 28.858) equal lme4's own `confint(fm1)` in the psych-r runtime, to three decimals.

**Ref:** `services/flow/{assist,assist_api}.py` (`gap_context`, `_implement_gaps`), `services/packs/methods.py` (`_covered`, `_expectation`), `apps/desktop/src/components/flow/{AssistPanel,FlowEditor}.tsx`, `components/packs/MethodDialog.tsx`, `tests/flow/test_assist.py`, `tests/packs/test_methods.py`

## DECISION-024: agy finds datasets and papers; ARE confirms each result before it can be added
**Context:** The user asked that agy's web search find datasets and papers for them, listed ready to download, add to ARE or drag onto the Canvas. The user also approved letting agy read 16 more open-data sites.
**Decision:** `services/intake/finder.py` (`/api/find`).
- **Search:** a read-only agy agent (`are-web-finder`: `search_web`, `read_url_content`, `finish`) searches under a budget of at most 4 searches and 6 pages, on the paper-research sites plus `DATA_DOMAINS`. Those sites were added to agy's `read_url` rules by `tools/agy_allow_research.py`; the settings file was backed up first as `settings.json.bak-2026-10-05`.
- **What comes back:** datasets come with a landing page, a direct file link, the licence as stated and a quote. Papers come with their page and a quote from the abstract.
- **The host checks every result:**
  - it fetches the landing page itself (`fetch_restricted` with the finder's sites, redirects followed by hand, private addresses refused);
  - a result is verified only when the quote, and for a dataset its file link, are on that page;
  - for the file, it reads type and size from the server with HEAD (https and public addresses only, redirects by hand, a GET for headers only when HEAD is refused) and rejects web pages posing as data.
- **Add to ARE** works only for files the catalog's URL import reads, within its size limit and without a sign-in. Zips and other formats are listed with "download it". The address is checked again at import, and a result that was already added is reused, not copied.
- **UI:** "Find online" on the Data page, "Find papers" in the Library, and a "Find online" tab in the Canvas palette.
  - Dataset results can be dragged onto the canvas, where they are imported and placed as a Dataset node.
  - Paper results can be dragged onto the canvas, where they open the §18 paper choices, or opened in the Library.
  - Earlier searches can be reopened, since a search takes about two minutes.
- **Nothing is downloaded without a click.**

**Rationale:** Same principle as paper research (DECISION-011): the agent proposes and the host verifies. A data link from the web is untrusted until ARE has seen it on its source page and asked the server what it is.
- In live runs with agy, "life expectancy at birth by country and year" found Our World in Data (verified and importable; 21,565 rows imported), the World Bank (verified; a zip) and a Eurostat page (not confirmed, rendered by JavaScript), in about 2 minutes.
- "Fitting linear mixed-effects models in R with lme4" found the lme4 paper and one more, both verified on arXiv.
- Dragging the OWID result onto the canvas placed a Dataset node and reused the copy already added.

**Ref:** `services/intake/{finder,find_api,research}.py`, `tools/agy_allow_research.py`, `apps/desktop/src/components/find/{FindPanel,findApi}.ts*`, `components/flow/FlowEditor.tsx`, `components/data-sources/DataSourceManager.tsx`, `components/library/LibraryPage.tsx`, `tests/intake/test_finder.py`

## DECISION-025: The similarity map and reports are reconnected, built from the user's own workspace and runs
**Context:** The v2 similarity layout (embeddings, UMAP, LanceDB, the §4A.1 toggle) and the report generator (Jinja2 templates, citation tracker) lost their way into the app when the old canvas and orchestrator were removed. What was left had two problems:
- the report renderer wrote a fixed "Environmental Impact Assessment" title and NDVI/EPA methodology into every report;
- the embedder fell back to word hashing without saying so, and could try to download its model.

The user asked to reconnect both and to update the codebase guide.
**Decision:**
- **Map** (`services/embeddings/workspace_map.py`, `/api/map`, the Map page): a lens on the user's own material, not the main surface.
  - **Items:** datasets, Library papers (once per title) and saved pipelines, each described in text.
  - **Vectors:** the local `all-MiniLM-L6-v2`, loaded with `local_files_only` and never downloaded. Vectors are cached in LanceDB by a hash of the item's text. The page names the backend, and the word-overlap fallback is called "not by meaning".
  - **Layout and links:** UMAP places the items, and the coordinates are cached until the item set changes. The page scales the layout and pushes overlapping cards apart, since UMAP puts near-duplicates almost on top of each other. Links join items above a threshold the user sets.
  - **Shared words on each link:** words in either title first, then words both texts use often, then words rare in the workspace. Ranking rarity alone picked words like "often" and "developed".
  - **The §4A.1 toggle:** a global switch (off means nothing is embedded and items sit in a grid), and "Leave out" for any item, which deletes its vector.
  - **Panel:** an item panel lists its most similar items with their cosine similarity, and opens the item in its own page.
  - **Fix:** `VectorStore.get_all` read through `search()`, which stopped at 10 rows; it now reads the whole table.
- **Reports** (`services/reports/pipeline_report.py`, `/api/reports`, "Report" on the Canvas toolbar and on Ask answers):
  - **Built from a run.** The run is the Canvas's last run only while every node ran in it and none has changed since, or the Ask session's run. Otherwise the pipeline is run first, from cache, and the report says so.
  - **Sections:** data, methods (settings as run, trust and references for pack tools and paper blocks), results (tables' first rows, charts drawn with matplotlib from the chart's own rows), sources and a code appendix.
  - **Citations:** results cite the datasets and referenced methods behind them, never themselves.
  - **Summary:** an Ask answer becomes the summary, labelled as written by the agent.
  - **Templates:** two built-in templates, plus plugins' `report_templates`. The v2 placeholders still work, and sections a template declares but ARE cannot fill are listed.
  - **Escaping:** all text from data goes through `md()`. Templates run in Jinja2's sandbox.
  - **Exports:** HTML (markdown-it, no raw HTML, charts embedded, printable to PDF), Word (python-docx: headings, tables, images) and Markdown (a zip with its charts).
  - **Viewing:** reports are shown in a sandboxed frame with a strict CSP.
  - **EIA text removed:** the fixed EIA text is gone from `render.py`. Activity names report runs "Report run".
- **Guide:** `docs/CODEBASE_GUIDE.md` is rewritten to describe the app as it is: live, built but not connected (the Rust canvas, the LangGraph orchestrator, transcription, Superset), and planned.

**Rationale:** Both features describe the user's own material and must not say more than it holds. The map shows which items are alike and why, using words that both items actually contain. The report states only what the run produced, cites where each result came from, and marks the one part a model wrote.
- **Live map:** the workspace's 20 items took 38 s for the first build (model load and UMAP), and 0.03 s once cached. The closest pairs: MedSAM2 and MedSAM (0.79; "medical, anything, segment, segmentation"), and the two Freireich remission datasets (0.75; "freireich, remission, placebo, relapse").
- **Live report:** a report from the Ask answer on asset-class returns took 1.2 s. It reused the session's run, drew both bar charts from their rows, and cited the sample dataset as a sample.

**Ref:** `services/embeddings/{workspace_map,map_api,embed,store}.py`, `services/reports/{pipeline_report,render,charts,export,api,citation_tracker}.py`, `services/reports/templates/`, `apps/desktop/src/components/{map,reports}/`, `components/flow/FlowEditor.tsx`, `components/home/AskSessionView.tsx`, `tests/test_workspace_map.py`, `tests/test_reports.py`, `docs/CODEBASE_GUIDE.md`
