# Implementation Plan: ARE v3, Paper-to-Block Engine + Research Objects

**Status (2026-10-01):** Approved. **P0 done** (installer hardening, shared types, spec/ADR updates). **P1 done except its acceptance target:** the pilot matched 16/20 with no false "ready" against a ≥18/20 target (`docs/intake_pilot_results.md`). The Method Card's LLM half now runs live through agy (MedSAM: 19/19 quotes verified), and S1b web research fills report gaps (DECISION-011). **P2 done:** all security tests pass on Podman, and 8/10 pilot repos build without human help, against a ≥7/10 target (`docs/build_pilot_results.md`). Builds now infer undeclared dependencies and must pass a smoke import in the run sandbox; the two failures need an approved patch (SatMAE) or an allowlist addition (hls-foundation-os). **F1–F4 done** (§12, DECISION-013/014): datasets, Authoring, Dashboards, Globe and the Canvas run on one DuckDB engine with no demo data; Home's Ask plans, runs, repairs and answers through canvas graphs. **P3/P4 first slice done** (DECISION-015/019): wrap → L0/L1 verify → register → Canvas node, proven on Segment Anything, MedSAM2 (Dice 0.919 against the authors' ground truth) and DeepForest (precision 0.80, recall 0.72 against the authors' boxes); L1 now checks agreement with the authors' ground truth, and adapters may not invent prompts. L2, the domain-shift check and the spot-check are next. **Domain packs (§13, DECISION-016):** framework, Packs page and Templates gallery done. The medical pack has 20 tools (17 Python, 3 R), all passing their golden tests (TotalSegmentator against the authors' reference segmentation, BiomedCLIP on the authors' example images, metafor and survival in R), plus 9 medical and 12 core templates. **R runtimes** (§13.4, DECISION-020) done. **Psychology pack** (§13.5) done: 8 R tools (scale scores, reliability, EFA, CFA, measurement invariance, mediation, mixed models, power), all passing golden tests against published results or simulated known values, 6 templates and a playbook. **Tailoring** (DECISION-018) done: the agent writes a changed copy of a tool, tested in the sandbox and installed after the user approves the diff. **Third-party pack install** (ZIP/GitHub) done: checked by `validate_pack_folder` in the plugin SDK (approved 2026-10-04). **Fitted simulation (§14, DECISION-017) done.** **P4 converters** (adapter chips) done. P5+ and F6 not started.
**Date:** 2026-09-30
**Touches:** orchestrator, sandbox (**approval required**), plugin-sdk (**approval required**), types, desktop UI, reports, embeddings, docs.

---

## 0. Summary

ARE v3 has two parts that work together:

1. **Paper-to-Block Engine (the core).** You drop in an arXiv link, DOI, PDF, GitHub repo or Hugging Face model. ARE turns the method into a **block**: typed, sandboxed, verified, citable and editable. You can then run it on your own data. Blocks go into a registry, so each paper is converted once and then reused by everyone.
2. **Research Objects (Foundry-style layer).** The main screen shows the things being studied: sites on a globe, facilities, products, organizations, scans, proteins, celestial objects. You don't wire nodes. You pick an object and ask a question, and ARE offers the blocks whose input types fit that object. Results come back as properties or new linked objects. The node pipeline stays available as "view source".

Pitch: *"Science publishes its methods as PDFs. ARE turns them into tools you can run on your own data, and lets you point them at the real world."*

---

## 1. Conflicts with the canonical spec (these need your approval)

| # | Spec today (`docs/ARE_architecture.md`) | v3 change |
|---|---|---|
| C1 | §0: the core mechanic is laying out dropped data by similarity | The core is paper → block + objects. The similarity layout becomes one **lens** (view), not the core |
| C2 | §7.4: two sandbox tiers, Extism/wasmtime and E2B | Adds a third tier, a **local container tier with GPU access** (see §7) |
| C3 | §6: plugin manifest v2 (`ui_components`, `backend_tools`, …) | Manifest v3 adds `kind: "block"` with typed ports, runtime, trust, license and provenance. v2 plugins keep working |
| C4 | CONTRIBUTING.md §2: no new external network calls from a sandbox tier | The **build phase** needs allowlisted network access (package indexes, Hugging Face, GitHub). The **run phase** stays network-off |
| C5 | README quick start says `pnpm tauri dev` | `apps/desktop/src-tauri/` does not exist. The docs need fixing (unrelated to v3, but found here) |

Once approved, P0 updates `ARE_architecture.md` §0, §6 and §7.4, and adds DECISION-006 to 009 to `docs/DECISIONS.md` (see §10). The duplicate `docs/ARE_architecture_v2.md` should be removed or marked superseded.

---

## 2. Vocabulary

| Term | Meaning |
|---|---|
| **Data type** | A typed artifact with metadata, e.g. `Raster` (CRS, bands, scale), `Volume` (spacing, orientation, modality, units). Stored as a file plus a JSON sidecar, addressed by content hash |
| **Block** | A runnable unit: typed inputs → typed outputs, plus parameters. It comes from a paper, a plugin, or the core library (the existing 93 nodes) |
| **Method Card** | A structured summary of what a paper's method needs and produces. **Every field quotes its evidence** (paper page/section, README line, code line) |
| **Adapter** | Generated, user-editable code that wraps a repo's entry point into the block contract |
| **Converter** | Deterministic (not LLM) code that changes representation: DICOM→NIfTI, reprojection, resampling, band reordering, unit scaling |
| **Connector** | A block that pulls external data, e.g. a Sentinel-2 image for an area over a date range via STAC |
| **Trust level** | ✅ Reproduced · ☑️ Example · ◻️ Smoke · 🧪 Reimplemented (defined in §3, S5) |
| **Object** | A real-world thing: Site, Facility, Organization, Product, Scan, Structure… It has properties, typed links, and provenance for every property |
| **Action** | A block offered on an object because the object's data (or a connector) can supply the block's inputs |
| **Lens** | A way to view objects or data: globe, 3D scan viewer, molecule, graph, table, timeline, similarity map |
| **Registry** | Content-addressed, signed store of built and verified blocks. Local first, shared later |

---

## 3. The paper → block pipeline

```
 link / PDF / repo / HF model / "describe a task"
        │
 S1 RESOLVE ────► artifact bundle + READINESS REPORT (≤60 s, no code executed)
        │           code ✓/✗ · weights ✓/✗/gated · example data ✓/✗ · licenses · GPU estimate
        │  already in registry? ──► install verified block (seconds) ──────────────┐
 S2 UNDERSTAND ─► Method Card (every field has an evidence quote; you can edit)    │
        │                                                                          │
 S3 BUILD ──────► sandboxed image (build network allowlisted, repair loop, cache)  │
        │                                                                          │
 S4 WRAP ───────► adapter + converters + parameters (editable code)                │
        │                                                                          │
 S5 VERIFY ─────► trust level + verification report                                │
        │                                                                          │
 S6 REGISTER ───► signed, content-addressed block package ◄────────────────────────┘
        │
 S7 USE ────────► palette · object actions · planner · domain-shift check · report citation
```

### S0 Intake
Accepts arXiv ID/URL, DOI, PDF upload, GitHub URL, Hugging Face model URL, or a plain-language task ("count tree crowns in drone RGB"). A task query searches the registry first, then papers that have code, then papers without code.

### S1 Resolve (orchestrator on the host; network allowed; **nothing from the repo is executed**)
- Paper metadata and PDF come from the arXiv API, Crossref (DOI) and the Semantic Scholar API. Full text is parsed with GROBID or an equivalent parser.
- Code is found through, in order: URLs in the PDF text, Hugging Face paper↔model links, GitHub search for the arXiv ID/title, Zenodo. The repo is pinned to a **commit SHA**.
- Weights come from Hugging Face model cards that cite the paper, GitHub release assets, or Zenodo. Google Drive or "on request" gets flagged as ⚠️ manual.
- Licenses for the code, the weights and any example data are collected separately.
- **Output:** the Readiness Report, shown in about a minute, before any compute is spent. This is the first defence against a disappointing experience (see §4).

### S1b Web research (agy; implemented 2026-10-01, DECISION-011)
- Runs only when S1 left gaps: no code, code not linked from the paper (found by search), weights or example data missing/unknown. `ARE_INTAKE_RESEARCH=auto|off`.
- Agent `are-web-research`: tools `search_web`, `read_url_content`, `finish` only (no file, shell or write tools), empty temporary workspace, hard budget in the prompt (≤3 searches, ≤4 pages). URL reads are allowed only for `RESEARCH_DOMAINS` (`services/intake/research.py`, applied to agy's settings by `tools/agy_allow_research.py`).
- Every finding `{kind, url, quote, source_url}` is re-checked on the host: both URLs must be https on `RESEARCH_DOMAINS` (no IP literals, so no requests to local services), the host fetches `source_url` itself and requires the quote and the finding's URL to be on that page.
- Verified findings are **suggestions** in `ReadinessReport.web_findings`; they never change the verdict or feed the build by themselves. A code suggestion offers "Use this repository", which starts a new intake with that URL as the query (so it goes through the normal, authoritative path).

### S2 Understand (LLM, text-only inputs)
- Inputs: the parsed paper, the README, and a static scan of the repo (argparse definitions, `__main__` blocks, `predict`/`infer` functions, `entry_points`, Dockerfile `CMD`, config files).
- Output: `method_card.json`. Every field has the form `{value, evidence:[{source, loc, quote}], confidence}`:
  - task, modality, **input contract** (format, spacing/resolution, orientation, bands, units, normalization, tiling), **output contract** (type, label map, units), parameters (plain-language docs and defaults from the paper), reported metrics (value, dataset, table/figure reference), hardware, entry-point candidates.
- A field with no evidence gets marked "unknown", never guessed silently. You can review and edit the card before building.

### S3 Build (**new container tier, see §7; approval required**)
- Environment detection, in order: Dockerfile → `environment.yml` → `pyproject.toml`/`setup.py` → `requirements.txt` → inferred from imports.
- A base image is chosen from a framework-era matrix: torch 1.x/CUDA 11, torch 2.x/CUDA 12, TF 2.x, CPU-only.
- **Repair loop** with a bounded number of attempts (default 5). The agent reads the build log and proposes a fix.
  - Dependency pin changes are auto-applied inside the sandbox and logged.
  - **Changes to the repo's source code go through the existing diff-approval gate** (DECISION-005). Nothing runs until you approve.
- Layers are cached by lockfile hash. A registry hit skips this stage entirely.

### S4 Wrap
- The agent generates `are_block.py` with a function `run(inputs, params) -> outputs` that calls the chosen entry point.
- Converters are **selected from the converter library** based on the Method Card's input contract and the input's metadata. They're deterministic; the LLM only picks which ones and in what order.
- Repo CLI/config options become block parameters with types, ranges and paper-quoted docs.
- The adapter is editable in the existing `InlineCodeEditor.tsx`. Editing it drops the trust level to "modified" until it's re-verified.

### S5 Verify (inside the sandbox)
| Level | Test | Badge |
|---|---|---|
| L0 Smoke | Synthetic input of the declared type → output of the declared type, not degenerate (not all zeros, not NaN, labels in range) | ◻️ Smoke |
| L1 Example | The repo's own demo input → matches its expected output file or the numbers its README reports | ☑️ Example |
| L2 Reproduced | The paper's eval data (or a public subset) → the reported metric within tolerance (default ±2% relative), citing the table/figure | ✅ Reproduced |
| Reimplemented | No code: the agent implements the method from the text. Only for non-learned methods (indices, formulas, statistical procedures), or learned ones whose weights exist | 🧪 Reimplemented |

Every run writes `verification.json` with logs, metric vs paper, weight hashes, commit SHA and image digest.

### S6 Register
The block package holds: `block.json` (manifest v3), `method_card.json`, `are_block.py`, lockfile, image digest, `verification.json`, and a signature. It's content-addressed. Weights are **referenced, not re-hosted**, when the license forbids redistribution.

Example `block.json`:
```json
{
  "kind": "block",
  "id": "paper.arxiv-2403.01234.lung-nodule-detect",
  "source": {
    "paper": {"arxiv": "2403.01234", "doi": "10.xxxx/xxxx"},
    "repo": {"url": "https://github.com/org/repo", "commit": "a1b2c3d"},
    "weights": [{"uri": "hf://org/model@rev", "sha256": "…", "license": "CC-BY-NC-4.0"}]
  },
  "inputs":  [{"name": "ct", "type": "Volume",
               "constraints": {"modality": "CT", "units": "HU", "spacing_mm": [1.5,1.5,1.5], "orientation": "RAS"}}],
  "outputs": [{"name": "nodules", "type": "Detections", "labels": "labels.json"}],
  "params":  [{"name": "score_threshold", "type": "float", "default": 0.5, "range": [0,1],
               "doc": "…", "evidence": "paper §4.2"}],
  "runtime": {"tier": "container", "image": "sha256:…", "gpu": {"min_vram_gb": 8}, "cpu_fallback": true, "network": "none"},
  "trust":   {"level": "example", "report": "verification.json"},
  "license": {"code": "Apache-2.0", "weights": "CC-BY-NC-4.0", "commercial_use": false}
}
```

### S7 Use
- **Library page:** registry search, the paper intake panel, trust badges, licenses.
- **Pipeline editor:** typed ports, with automatic converters shown as small grey "adapter" chips you can inspect.
- **Objects:** the block shows up as an action on any object whose data fits (§5).
- **Domain-shift check before running:** ARE embeds your inputs with the existing embeddings service and compares them with the paper's example data. If they're far apart, it warns: "your data looks different from what this model saw".
- **Spot-check:** you label a handful of outputs (e.g. 10) to estimate accuracy on *your* data. The estimate is stored on the run.
- **Reports:** a Methods paragraph is generated per run, with citation, commit, weight hash, trust level and license (extends `services/reports/citation_tracker.py`).

---

## 4. Closing the gaps (where seamlessness breaks, and how)

**Design principles**
1. **Most users never convert a paper.** They pick an already-verified block from the registry and it installs in seconds. Conversion is a one-time cost per paper, paid once globally.
2. **Fail fast and visibly.** The Readiness Report arrives before any compute, so bad news comes in 60 seconds, not 20 minutes.
3. **Metadata-rich types make conversions deterministic.** The LLM handles judgement calls (reading, wrapping, repairing). Every such result is then checked by actually running it.
4. **Every stage is resumable and useful on its own.** A failed build still leaves a useful Method Card and links to similar blocks that do work.

| # | Gap | What goes wrong | How ARE closes it | What honestly remains |
|---|---|---|---|---|
| G1 | No code, or links are dead | Nothing to run | Multiple resolver sources. The Readiness Report says so in about a minute. Offers similar verified blocks, or 🧪 reimplementation for non-learned methods | Learned models without weights can't be recreated (that would need training data and compute) |
| G2 | Dependency hell (old CUDA/torch pins) | Build fails | Framework-era base images, a bounded repair loop, a layer cache, and prebuilt images from the registry | Some very old repos won't build; they're marked "needs a human" |
| G3 | **Silent input mismatch** (spacing, HU window, band order, reflectance scale, CRS) | The model runs but outputs garbage | The input contract is quoted in the Method Card. Data types carry metadata. Converters are deterministic. Output sanity checks run. L1 on the paper's example runs first | Preprocessing the paper never documents can still slip through; the domain-shift and spot-check steps catch most of it |
| G4 | **Domain shift** (your scanner or forest differs from theirs) | The model is valid but wrong for your data | The domain-shift check warns you. Spot-checks estimate accuracy. The report states the trust level | This is a scientific limit, not a software one. ARE makes it visible; it can't remove it |
| G5 | Eval data is gated or huge | Can't reach ✅ | Tiered trust; reproduce on a subset; community-contributed verification runs | Many blocks will sit at ☑️ Example, and that's labelled honestly |
| G6 | Parameter names are cryptic | Users can't tune | Method Card maps them to plain language, with paper quotes and defaults | — |
| G7 | Outputs are raw (class indices, logits) | Results are meaningless | Label maps and units come from the card; output types carry them | — |
| G8 | Block A's output doesn't fit block B's input | Composition fails | Type-directed planner inserts converters automatically and shows them as chips | Some conversions are lossy; ARE warns about them |
| G9 | Slow builds or big models | Waiting | Registry cache, staged progress UI, background builds, VRAM check up front, CPU fallback | macOS has no GPU in containers (D1) |
| G10 | Licenses (non-commercial weights, GPL code) | Legal risk | Licenses on the card and badge, in reports; weights referenced, not re-hosted | You remain responsible for how you use the output |
| G11 | Malicious repos (pickle weights, `setup.py`) | Host compromise | §7: build and run only in the container; no network at run; picklescan; nothing from the repo runs on the host | Container escapes are still a theoretical risk; gVisor is a hardening option |
| G12 | LLM misreads the paper | Wrong contract or parameters | Every field needs evidence or is marked unknown; the card is editable; verification catches functional errors | Subtle misreadings that still pass L1 |

**What you see during conversion** (the intake panel):
```
[ paste link, or describe a task ]
 ✓ Found        arXiv 2403.01234 · org/repo@a1b2c3d · weights on HF (Apache-2.0)        12 s
 ✓ Understood   in: CT volume 1.5 mm, HU · out: nodule boxes (3 classes) · 8 GB VRAM      41 s
 ◐ Building     torch 2.1 / CUDA 12.1 · fix 1/5: pinned numpy<2 (auto)                    …
 ○ Verifying
 ○ Ready
```
If the block is already in the registry: `✅ Reproduced · installed in 18 s`.

---

## 5. Research Objects layer (Foundry-style) and the globe

**Object service:** a new `services/objects/`.
- **Core types:** Place, Site (area polygon + time range), Facility, Organization, Product, Person, Document/Paper, Dataset, Study/Scan, Sample, Structure (protein), CelestialObject.
- **Plugins can declare new types** (manifest v3 `object_types`).
- **Properties and typed links**, e.g. `manufactured_by`, `located_at`, `certified_by`, `derived_from`.
- **Every property records its provenance:** the block run, source and time that produced it.

**Actions by type matching:** an object offers every block whose inputs can be satisfied by:
- the object's own properties;
- a connector (Site → `Raster` via STAC; Facility → `Geometry` via geocoding);
- a chain of converters.

The planner does a bounded graph search over blocks, connectors and converters. The LLM ranks only the candidates that survive the search. Results are written back as properties or new linked objects.

**Lenses (all WebGL/WebGL2-safe, per CONTRIBUTING.md §4):**

| Lens | Library | Notes |
|---|---|---|
| Globe | MapLibre GL JS globe + deck.gl layers (recommended), or CesiumJS for 3D terrain (D4) | Existing `EarthMapViewer.tsx` (react-leaflet, 2D) stays for simple maps |
| Scan | NiiVue | CT/MR volumes and masks |
| Molecule | Mol* | PDB/mmCIF |
| Graph | Existing canvas | Object links |
| Table | Existing data grid | — |
| Timeline | New | Time-stamped properties and runs |
| Similarity | Existing `services/embeddings` | Now a lens; later also a method map (§9) |

**Pages:**
- **Investigate:** globe + object graph + actions.
- **Library:** registry + paper intake.
- **Pipelines:** the existing `PipelineEditor.tsx`, now "view source".
- **Reports.**

The 93 existing nodes become the hidden-by-default **core library** that the planner builds with.

**Headline demos:**
1. **Site → satellite → paper block → globe.** Draw a site → ARE pulls a Sentinel-2 time series → runs a tree/canopy paper block → shows before/after on the globe, with a cited Methods paragraph.
2. **Scan → paper block → volume viewer.** Drop a CT study → ARE runs a segmentation paper block → masks appear in the volume viewer, with the domain-shift warning shown if it applies.
3. **Product → organization → facility → site.** Drop a product ad → the sourcing plugin finds the manufacturer (an Organization) → its Facility → a Site → the same satellite blocks from demo 1 run on it. This proves that sectors link up.

---

## 6. Changes by module

| Module | Change | Approval |
|---|---|---|
| `services/orchestrator/api.py` | **Fix plugin install:** manifest `id` is used unsanitised as a directory name in both the zip and GitHub paths (`PLUGINS_DIR / plugin_id` → `shutil.rmtree`), which allows path traversal; no validation runs before install; the GitHub path assumes a `main` branch. Fix: slug-validate the id, resolve the path and check it's inside `PLUGINS_DIR`, call `validate_plugin_manifest` first, resolve the default branch | No (single file, orchestrator) |
| `services/intake/` (new) | Resolver, PDF parsing, Method Card extraction, Readiness Report, intake job state | No |
| `services/sandbox/` | New container tier: build and run, network policy, limits, GPU passthrough, pickle scanning | **Yes (CONTRIBUTING.md §2)** |
| `packages/plugin-sdk/validator.py` | Manifest v3 (`kind: block`, typed ports, runtime, trust, license, `object_types`) alongside v2 | **Yes (CONTRIBUTING.md §2)** |
| `packages/types/src/` | New `data.ts` (data types + metadata), `block.ts`, `object.ts`. Python mirror in `services/common/are_types/` | No |
| `services/converters/` (new) | Deterministic converters: dcm2niix, SimpleITK resample/reorient, rasterio reproject/resample, band ops | No |
| `services/registry/` (new) | Local content-addressed store, signing, install | No (local). Shared registry later: D6 |
| `services/objects/` (new) | Object store, links, provenance, action resolution | DECISION-006 (store choice) |
| `services/orchestrator/graph/engine.py` | Planner becomes type-directed (blocks + connectors + converters); LLM ranks candidates | No |
| `services/reports/citation_tracker.py`, `render.py` | Methods section: citation, commit, weights hash, trust, license | No |
| `services/embeddings/` | Domain-shift distance API; similarity as a lens | No |
| `apps/desktop/src/components/` | Library + intake panel; typed ports, adapter chips, status lights, output preview (lessons from KNIME); Investigate page (globe, NiiVue, Mol*) | No (new UI deps listed in D4) |
| `docs/` | Update ARE_architecture.md §0/§6/§7.4; add DECISION-006 to 009; fix README quick start | No |

---

## 7. Security model for the container tier (plan only; needs approval)

- **Where it runs:**
  - Linux: rootless Podman or Docker; gVisor (`runsc`) is an optional hardening step.
  - Windows: Podman (WSL2 machine, rootless; preferred, DECISION-012) or Docker Desktop with WSL2 (CUDA passthrough is supported).
  - macOS: no GPU inside containers (D1).
- **Build phase:**
  - Network limited to an allowlist: PyPI, conda-forge, huggingface.co, github.com, and the hosts the Readiness Report resolved.
  - No host mounts except an empty build context. No host secrets.
  - `setup.py` and install scripts run **only** here.
- **Run phase:**
  - `--network none`, read-only root filesystem, `--cap-drop ALL`, `no-new-privileges`, pids/memory/time limits, GPU device only when the block declares it.
  - Inputs mounted read-only; a single output directory is writable.
- **Weights:** safetensors preferred. Pickle formats (`.pt`, `.pth`, `.ckpt`) are scanned with picklescan and loaded **only inside the container**. The host never deserialises model files.
- **Host side:** parses text and JSON only (PDF text, README, static code scan). Nothing from a repo is imported or executed on the host.
- **Registry:** packages are signed. The signature and image digest are checked before running. Install re-runs L0.
- **Tests (CONTRIBUTING.md §5), added to `tests/sandbox-security/`:**
  - no network at run time (DNS and socket attempts fail);
  - filesystem escape attempts;
  - a malicious pickle payload stays contained;
  - host secrets are absent from the environment;
  - resource-limit kill works;
  - a malicious `setup.py` can't reach non-allowlisted hosts during build;
  - a tampered registry package is rejected.

---

## 8. Phases

| Phase | Scope | Acceptance criteria | Tests |
|---|---|---|---|
| **P0 Foundations** | Installer fix (§6); data types in `packages/types` + Python mirror; spec/ADR updates; README fix | Path-traversal ids rejected; invalid manifests rejected before touching disk; docs match reality | Unit tests for installer; types compile; example plugin still renders (CONTRIBUTING.md §5) |
| **P1 Intake (read-only)** | Resolver, Method Card, Readiness Report, Library page. **No code execution** | On the pilot set (§9), readiness correct for ≥18/20 (manually checked); 100% of non-unknown card fields carry evidence; report ≤60 s | Resolver fixtures (recorded HTTP); card schema tests |
| **P2 Container tier** *(approval)* | Build/run tier, network policy, limits, GPU, picklescan | All §7 security tests pass; ≥7/10 pilot repos build without human help | `tests/sandbox-security/` extended |
| **P3 Wrap + Verify** | Adapter generation, converter library, L0/L1 (L2 where eval data is public) | ≥7/10 pilot papers reach ☑️ automatically; ≥9/10 with ≤1 approved patch; median cold conversion ≤20 min | Converter golden tests; verification fixtures |
| **P4 Canvas integration** | Typed ports, adapter chips, trust badges, status lights, output preview, domain-shift check, spot-check | Registry install → first run ≤60 s; mismatched types get a converter or a clear error, never a silent wrong run | Extend `tests/e2e/` against the Vite web build (Tauri shell not present yet; when added, use `tauri-driver`, per CONTRIBUTING.md §4); `wasm-bindgen-test` if `canvas-engine` changes |
| **P5 Objects + lenses** | Object service, actions by type matching, Investigate page, globe, NiiVue, Mol* | Demos 1–3 (§5) run end to end on real data | Object/provenance unit tests; planner search tests |
| **P6 Registry sharing** | Shared registry, publish/verify flow | Decided in D6 | Signature/tamper tests |
| **P7 Reports + discovery** | Methods-section generation; method map (similarity over Method Cards); multiverse variant runs (swap models/parameters, report agreement) | Report reproduces from the run log alone | Report snapshot tests |

---

### P3/P4 implementation slice (2026-10-01)

The first end-to-end slice: a built repository becomes a verified block that runs as a Canvas node on the user's data.

- **Adapter contract** (`services/blocks/adapter.py`). The block runs as `python /in/.are/are_block.py` in the run
  sandbox (no network, read-only root, `/in` read-only, `/out` writable). Inputs arrive as `/in/<port>/` (a folder of
  files) or `/in/<port>.parquet` and `.csv` (tables); parameters arrive in `/in/.are/params.json`. Outputs are written
  the same way to `/out`, plus `<port>.json` or `<port>.txt` for JSON and text. The adapter travels in `/in`, so the
  image and the sandbox code stay unchanged, and editing an adapter never rebuilds an image.
- **Wrap (S4)** (`services/blocks/wrap.py`). Inside the sandbox ARE lists the repository, its README, its entry points
  and the fetched weights. The model (Claude → agy → Ollama) gets these plus the Method Card and writes the adapter,
  the typed ports (`DataTypeName`), the parameters (with paper evidence) and the repo's own example input if one
  exists. The host checks the proposal (Python syntax, known types, port names), then verifies it. When verification
  fails, the sandbox error goes back to the model for a corrected adapter, at most twice.
- **Verify (S5)** (`services/blocks/verify.py`). **L0 Smoke** uses a synthetic input generated per type (Image2D PNG,
  Table, TimeSeries, Audio WAV, Volume NIfTI, Document text). It checks that every declared output exists and is not
  degenerate (not empty, not all one value, no NaN-only columns). **L1 Example** runs the repo's own example input
  from the image; the block counts as L1 when the outputs pass the same checks and match the repo's expected output
  file when one exists. `verification.json` records levels, logs, timings, the image, the commit and the adapter hash.
- **Register (S6)** (`services/blocks/registry.py`). `data/blocks/registry/<id>/` holds `block.json` (manifest v3),
  `method_card.json`, `are_block.py`, `verification.json` and the lockfile. Editing the adapter sets trust to
  "modified" until it is re-verified.
- **Canvas (P4)** (`services/flow/nodes_blocks.py`). Every registered block is a node in a "Paper blocks" category:
  typed ports from `block.json`, parameters as forms, and a trust badge. A new `files` port type carries folders of
  images, volumes or audio; a `file_source` node reads a local folder, and the output view shows image galleries.
  The cache key includes the block's adapter hash and image, so a re-wrapped block never reuses stale results.
- **Library (S7)**: "Wrap as block" on a built paper, live wrap progress, a block list with trust badges, re-verify,
  adapter editing and "Open on Canvas".

Not in this slice: automatic converters between data types (P4 adapter chips), the domain-shift check, the
spot-check, L2 reproduction, and object actions (P5).

## 9. Pilot set (P1–P3)

Candidates. **Licenses and weight availability get confirmed in P1**; any that fail are swapped out.
- **Medical imaging:** TotalSegmentator; MedSAM; a pretrained nnU-Net task; two MONAI Model Zoo bundles (an "easy" control, since they're already packaged).
- **Earth observation:** DeepForest (tree crowns, RGB); Prithvi (NASA/IBM HLS foundation model); Meta/WRI high-resolution canopy height; segment-geospatial (samgeo); Clay.
- **Negative controls:** two papers with no code (should end in a "similar blocks / 🧪" outcome); one with gated weights (should end in a clear manual step).
- The other slots, to reach 20, get filled in P1 with recent papers from the same two areas.

Medical imaging and earth observation come first because they share the machinery: image models, Hugging Face weights, a GPU runtime, and raster/volume viewers. That's one engine for two headline demos.

---

## 10. Open decisions (need your call)

| # | Decision | Options | Recommendation |
|---|---|---|---|
| D1 | GPU on macOS (no GPU inside containers) | CPU-only on Mac; native venv with weaker isolation; optional remote GPU provider (needs network approval) | CPU-only on Mac for v3; revisit remote GPU later |
| D2 | Build-phase network allowlist (CONTRIBUTING.md §2) | Approve the list in §7 / edit it | Approve, with per-build host logging |
| D3 | Object store → DECISION-006 | SQLite; DuckDB (LanceDB stays for vectors) | SQLite for objects and links; DuckDB for analytics later. **Decided 2026-10-08: SQLite** |
| D4 | Globe library | MapLibre GL globe + deck.gl; CesiumJS | MapLibre + deck.gl first (lighter, React-friendly); CesiumJS only if 3D terrain is a must. **Decided 2026-10-08: MapLibre GL + deck.gl** |
| D5 | LLM for Method Card, adapter and repair | Claude API; local model; both | API by default (papers are public; **your data is never sent**); local as an option |
| D6 | Shared registry hosting and publishing rights | Self-hosted; GitHub-backed index; none yet | Local-only until P6. **Decided 2026-10-08: GitHub-backed index; only you publish** |
| D7 | Existing 93 nodes | Keep visible; hidden core library | Hidden core library, searchable |

---

## 11. Out of scope for v3
- Training or fine-tuning models inside ARE. This is the obvious v4, and it's what fixes domain shift (G4).
- Clinical or diagnostic use. Medical blocks are labelled "research use only".
- Social media / sourcing data plugins beyond what demo 3 needs. They stay ordinary v2/v3 data plugins.
- Tauri packaging.

## 12. Functionality pass F1–F6 (added 2026-10-01; replaces all demo and fake behaviour)

The audit (`docs/ui_audit.md`) found that most pages run on hardcoded data and several actions fake their results.
The user asked for every page to become full stack: real backend features where the page is useful, removal where it
isn't, and every visible control doing what it says. Each phase ships end to end (backend, API, UI, tests); no fake
data or timers survive a phase.

| Phase | Scope | Acceptance |
|---|---|---|
| **F1 Data foundation** (done) | New `services/data/`: SQLite catalog + DuckDB engine. Ingest: upload (CSV, TSV, Excel, Parquet, JSON, JSONL, GeoJSON), local file by reference, http(s) URL, SQLite/DuckDB database tables; other databases through SQLAlchemy when a driver is installed. Each dataset gets a profile (types, nulls, distinct values, min/max/mean, top values), a preview, and refresh, export (CSV/Parquet/Excel) and delete. A structured **query API** (select, filters, group by, aggregates, sort, limit, calculated fields in a safe expression language compiled to SQL, never raw SQL from the UI). The Data page and Grid are rebuilt on it. The demo CSVs become an opt-in "Load sample data" action that imports them as datasets tagged `sample`. | Every Data page control calls the backend. Group-by on 1M rows takes under 2 s. API and expression-safety tests. |
| **F2 Visual analytics** (done) | **Authoring**: fields from the dataset schema; Columns/Rows/Color/Size/Label/Filter shelves become a query spec; Show Me; server-side calculated fields; multiple sheets, saved. **Dashboards**: persisted; widgets are saved sheets or queries; global filters; refresh re-queries; export CSV/PNG/PDF. **Globe**: any dataset with lat/lon or GeoJSON, value/colour/size encoding, sampling for large data. Preset dashboards, mock arrays and fake layers are removed. | Sheet → dashboard → globe round trip on an uploaded dataset; widget data matches a direct query. |
| **F3 Canvas engine** (done; 42 nodes; catalog is `GET /api/flow/nodes`) | The backend node catalog (`GET /api/pipeline/nodes`) is the single source of truth: typed ports and parameter schemas, with the UI generating forms (column pickers from upstream schemas). The executor stores each node's output as a Parquet artefact with a cache key, and supports per-node preview, error, re-run-from-node and cancel. Core node families: I/O, transforms (filter, select, sort, join, union, pivot/unpivot, aggregate, rename/retype, fill missing, dedupe, sample, formula, conditional split), analysis (descriptive stats, correlation, hypothesis tests, regression, classification, clustering, anomaly detection, PCA, time series, feature importance), charts, text/audio (faster-whisper transcription, cleaning, keywords, topics), simulation (Monte Carlo, synthetic data, time-series generator, Gaussian plume dispersion), AI (LLM prompt via LLMRouter/agy, embeddings), report builder. A pipeline exports as a Python script. Nodes without an implementation are hidden (decision D7). The fake App.tsx analysis/simulation flows, the fake transcription widget and the random-data viewers are removed. | Every visible node runs; a 6-node pipeline re-runs from the middle using the cache; the exported script reproduces the output. |
| **F4 Home and agent** (done; DECISION-014) | Home shows real recent items (datasets, dashboards, sheets, pipelines, papers, builds). The Ask box drives the orchestrator: real plan and log, with results as canvas nodes. Suggestions are derived from the user's datasets. The telemetry drawer shows real spans. | No hardcoded content on Home. |
| **F5 Main features** | P3 (wrap + verify) and P4 (paper blocks as canvas nodes), as planned in §8. | §8 criteria. |
| **F6 Sector plugins** | Earth observation (STAC scene search, Sentinel/Landsat), medical viewers, public social sources, product sourcing, built as plugins on the F1/F3 engine. | Per plugin. |

**F4 design (2026-10-01).** The LangGraph orchestrator behind the old Home and Agent Console invents its plan (rule
based) and its "diff" (a hardcoded example), and plans nodes for the removed canvas. F4 replaces it with **Ask**, built
on the F3 engine:
- `services/flow/agent.py`: a question (plus the datasets in scope) becomes a canvas graph. The LLM (Claude → agy →
  Ollama, `services/flow/llm.py`) sees only the live node catalog and the dataset schemas, and returns nodes, edges,
  parameters and a one-line reason per node. The host validates it (node types, parameters and options, port types,
  required inputs, cycles), runs it on the flow engine, and on real errors sends them back with the columns each failing
  node actually received, up to 2 repairs. A last call reads the answer nodes' outputs and writes the answer in prose.
  Sessions persist under `data/flow/ask/`; the graph opens in the Canvas with its run.
- Suggestions are deterministic templates over dataset profiles (measure by category, trend over time, distribution,
  correlation, outliers, segments), so they run with no LLM at all.
- `GET /api/home/recent` merges datasets, sheets, dashboards, pipelines, Ask sessions, papers and builds;
  `GET /api/activity` lists real recent work (flow runs with per-node timings, Ask sessions, intake jobs, builds).
- The mic button records audio and transcribes it locally with faster-whisper (`POST /api/ask/transcribe`).
- Removed: `BIStudio` constants and timers, `AgentConsole`, `TelemetryDrawer`, the `/api/v1/orchestrator/*`,
  `/api/nodes/plan` and old `/api/pipeline/*` routes (and the old pipeline runner they served), and the Superset mock
  guest token (the endpoint returns 503 unless Superset is configured).

Removed outright: the social media panel's invented posts, "recent reports", preset dashboards, the fake data
sources and the scripted simulation flow. The Superset panel is shown only when `SUPERSET_URL` is set.

## 13. Tool library and domain packs (approved 2026-10-01; medical pack first)

**Build plan (2026-10-01).**
- **Packs** live in `packs/<id>/` (first-party, in the repo) with `pack.json`, `tools/`, `runtimes/`, `templates/`,
  `playbook.md` and `knowledge/`. `services/packs/` loads and validates them. Installing third-party packs from a zip or
  GitHub needs `packages/plugin-sdk/validator.py` to accept `kind: "pack"`: that is a diff for approval (CONTRIBUTING.md §2),
  not applied.
- **Runtimes** are ARE-owned images, one per family of tools. Each is built from a local source folder holding a
  requirements list, the model files and a `main.py` that imports what the smoke test must import. The build goes
  through the existing hardened builder: a subclass overrides only `fetch_source`, so builds still use the
  allowlisting proxy, CPU torch pinning, the pickle scan and the smoke import, and nothing under `services/sandbox/`
  changes. Model files (weights, tokenizers, configs) are downloaded on the host from their official source, with
  sha256 recorded; they are never executed on the host. **R tools need an R runtime**, which this builder cannot make
  (it installs pip packages only); an R base image is a sandbox change and goes to approval separately.
- **Tools** are scripts with `tool.json` (typed ports and parameters, as for paper blocks), run with the paper-block
  adapter contract in the run sandbox (no network) on their runtime image. **Golden tests** (`tests/<case>/` with
  inputs, parameters and expected outputs whose values are independently known, e.g. textbook datasets and
  hand-computed 2×2 tables) give the trust level "tested". Every tool is a Canvas node (category = the pack), so Ask
  can plan with it too.
- **Templates** are ready-made graphs (tools, paper blocks and core nodes already connected) that declare which
  inputs the user must supply (a folder, a dataset, a column). "Use template" asks for those inputs, opens the graph
  on the Canvas and can run it. Core templates cover general analyses; each pack adds its own.

**Medical pack, contents.**
- Statistics and reporting tools (runtime `medical-core`: lifelines, statsmodels, scikit-learn, tableone, pingouin,
  SciPy):
  - Kaplan-Meier with the log-rank test; Cox regression with a proportional-hazards check;
  - ROC with a confidence interval and Youden threshold; diagnostic accuracy with Wilson intervals; calibration;
  - Table 1; agreement (Cohen's κ, ICC, Bland-Altman); sample size and power; random-effects meta-analysis.
- Imaging utilities (same runtime: nibabel, SimpleITK, pydicom, dicom2nifti): DICOM series → NIfTI; volumes per label
  in mL; slice previews with mask overlay.
- Pretrained and fine-tuned models, each a runtime plus a tool:
  - **TotalSegmentator 2.18** (CT organs; fast 3 mm model on CPU);
  - **TorchXRayVision 1.5** (chest X-ray: 18 findings, DenseNet trained on 8 datasets);
  - **BiomedCLIP** (Microsoft, zero-shot labels for medical images);
  - clinical entity extraction (`d4data/biomedical-ner-all`);
  - de-identification (`obi/deid_roberta_i2b2`);
  - **MedSAM2** (2025) through the paper-block pipeline: the CT-lesion, MRI liver-lesion and heart-ultrasound
    fine-tunes plus the latest general model, segmenting from box prompts.
  - Gated models (MedGemma, BiomedParse) need the user's licence acceptance and token, which ARE never passes into a
    sandbox; they are listed and skipped.
- Templates:
  - CT organ volumes (NIfTI or DICOM);
  - chest X-ray screening;
  - zero-shot image labelling;
  - survival by group;
  - diagnostic accuracy study (STARD);
  - Table 1;
  - inter-rater agreement;
  - meta-analysis;
  - clinical notes: de-identify, then extract entities;
  - trial sample size;
  - lesion measurements with MedSAM2.

**13.4 R runtimes and tools (planned 2026-10-04; the builder change waits for approval).**
- **Builder** (`services/sandbox/container/`, proposal `docs/proposals/2026-10-04-builder-r-runtimes.diff`):
  - a separate R build path; the Python path is unchanged;
  - base image `rocker/r-ver:4.6.1` (Ubuntu noble), with CRAN binaries from Posit Package Manager at a pinned snapshot date;
  - the same hardened build container and allowlisting proxy, plus R-only hosts;
  - every package is loaded once with the network detached;
  - the pickle scan runs on a networkless Python image, and the smoke test runs `Rscript` in the run sandbox.
  - Tests: `tests/sandbox-security/test_r_runtime.py`, run against the proposal until it is applied.
- **Packs** (done, inert until the builder change lands):
  - `RuntimeSpec.language = "r"` with `r_packages` and `cran_snapshot`;
  - `runtimes.py` refuses to build an R runtime on the Python path;
  - the shared helpers a tool gets, and its hash, are filtered by language (`are_io.py` or `are_io.R`), so adding R helpers did not invalidate any Python tool's tests.
- **Medical pack:**
  - runtime `r-stats` (jsonlite, metafor, survival; snapshot 2026-10-01);
  - tool `meta_analysis_metafor`, the R reference implementation, checked by the same metafor-published BCG cases as the Python tool.
- **Status (2026-10-04):**
  - The builder change was approved and applied. The first live build showed two needed fixes, now proposed in `docs/proposals/2026-10-04-builder-r-cdn-and-scan.diff`: Package Manager redirects binary downloads to `rspm-sync.rstudio.com`, and the R scan needs `workdir=/in`.
  - With them, a verification build of `r-stats` took 54 s (jsonlite 2.0.0, metafor 5.2.1, survival 3.8.12).
  - All three R tools passed their golden tests: `meta_analysis_metafor` (BCG, DL and REML), and `km_survival_r` and `cox_regression_r` (Freireich).
- **Next:** R runtimes for the psychology pack (psych, lavaan, lme4).
- **Later, also a trust-boundary change:** third-party packs with R tools need the plugin SDK validator to accept `language: "r"`.

**13.5 Psychology pack (done 2026-10-04).**
- **Runtime** `psych-r` (R, snapshot 2026-10-01): jsonlite, psych, GPArotation, lavaan, lme4, lmerTest, pwr.
- **Tools**, each checked by golden tests with independently known answers:
  - scale scoring (reverse keys, mean or sum, a minimum share of answered items): hand-computed scores;
  - reliability (Cronbach's α, standardised α, McDonald's ω, item-total correlations, α if an item is dropped): α and item statistics against their closed-form formulas; ω against data simulated from a one-factor model with known ω;
  - exploratory factor analysis (KMO, Bartlett, parallel analysis, minres/ML with oblimin/varimax/promax): recovers the loadings and number of factors of a simulated structure;
  - confirmatory factor analysis (lavaan syntax): the Holzinger-Swineford three-factor model against the published lavaan tutorial;
  - measurement invariance (configural, metric, scalar by group): Holzinger-Swineford by school against the tutorial;
  - mediation (indirect effect with a bootstrap CI): recovers a known indirect effect in simulated data;
  - linear mixed models (lme4 with Satterthwaite tests): sleepstudy against the lme4 paper (Bates et al. 2015);
  - power analysis (pwr: t-tests, correlation, one-way ANOVA): Cohen's tables, cross-checked with statsmodels.
- **Templates:**
  - questionnaire check (scores, reliability, EFA);
  - CFA measurement model;
  - measurement invariance across groups;
  - mediation;
  - repeated measures with a mixed model;
  - sample size.
- **Playbook:** APA 7/JARS reporting; reliability and fit-index caveats; Barr et al. on random effects.

**Previous proposal text, kept for reference:**

**Today.** Plugins install from a zip, a GitHub repo or a folder, with a hardened, validated installer. A manifest can declare agent tools, a knowledge bank, a model and report templates. `script_library/` holds 6 small scripts with manifests, and `services/embeddings/script_indexer.py` can embed them into LanceDB for search. None of this reaches the Canvas or Ask yet, the scripts have no tests, and the plugin tool tiers (`wasm`, `e2b`) are not wired to the container sandbox.

**Proposal.**
- **Tool** = a Python or R script plus a manifest. The manifest has typed inputs and outputs (the same port types as Canvas nodes and paper blocks), parameters with documentation, a licence, provenance and **golden tests** (fixture input → expected output). Every tool becomes a Canvas node automatically and runs in the run sandbox on a shared "tools" image (Python scientific stack; R with tidyverse, lme4, psych, lavaan, survival). A tool counts as verified when its golden tests pass in the sandbox, with the same trust badges as paper blocks.
- **Domain pack** = a plugin (manifest `kind: "pack"`) bundling:
  - tools;
  - a knowledge bank (reference documents and standards, embedded for retrieval and cited in answers);
  - instructions (a playbook: how analyses are done in this field, conventions, pitfalls);
  - reference datasets;
  - models: fine-tuned weights with model cards, run as blocks;
  - report templates.

  Packs install with the existing installer.
- **Agent use.** Ask retrieves the relevant tools and playbook sections for a question and plans with them alongside the core nodes. When a tool needs tailoring, the agent writes a modified copy. You see the diff and approve it (the CONTRIBUTING.md diff gate). The copy is checked against the original's golden tests and saved as your variant, marked "modified".
- **Content.** Tools are curated by wrapping established open-source functions (scipy, statsmodels, pingouin, lifelines, scikit-learn; R psych, lavaan, lme4, survival), not hand-written. Starting packs:
  - psychology (scale scoring, reliability, factor analysis, mixed models);
  - medical (survival, ROC, DICOM/NIfTI, MONAI blocks);
  - earth observation and geography (STAC search, indices, change detection, zonal statistics);
  - business (cohorts, RFM, forecasting, A/B tests);
  - language (tokenising, sentiment, topics, named entities);
  - AI evaluation (metrics, robustness and bias tests);
  - history (date normalisation, gazetteer geocoding).

## 14. Simulation fitted to real data (proposed 2026-10-01, not started)

**Today.** The simulation nodes (Monte Carlo, synthetic data, time-series generator, Gaussian plume) generate from parameters the user types in.

**Proposal: "fit, then simulate" nodes.** Each one learns from a real dataset and reports how well it reproduces held-out real data.
- **Tabular:** a Gaussian-copula synthesiser (marginals, rank correlations, category frequencies), with an optional CTGAN, plus a fidelity report (per-column distance, correlation error) and a privacy check (no copied rows, nearest-neighbour distance).
- **Time series:** fit ETS, ARIMA or a seasonal block bootstrap, then simulate many futures and scenarios with shocks.
- **Social media:** fit a self-exciting (Hawkes) process or cascade model to post and reshare timestamps, then simulate interventions (for example "reshares −20%"), including agent-based spread on an inferred network.
- **Satellite:** fit a per-region harmonic NDVI model to a STAC time series, then simulate drought or deforestation scenarios as rasters. A land-cover transition (CA-Markov) model is fitted from two classified maps and projected forward. This depends on the earth-observation pack (§13).
- **Calibrate:** tune any simulation's parameters to match observed data (approximate Bayesian computation or Bayesian optimisation).

## 15. Interface redesign (started 2026-10-04)

**Why:** the interface showed the patterns critics list as signs of AI-generated UI. It used navy with Tailwind -400
accents and violet tags, blur glass, a gradient primary button, emoji icons, and a centred greeting hero over identical
cards. Its text was low-contrast and low-density. The research, the decisions and every value are in `docs/DESIGN.md`.

**Plan (frontend only, `apps/desktop/src`):**
1. **Foundation:**
   - colour, type, shape and motion tokens for a light theme (default) and a dark theme in `index.css`;
   - IBM Plex Sans, Serif and Mono instead of Plus Jakarta Sans and Inter;
   - the shared style helpers (`data-sources/styles.ts`) rebuilt on the tokens;
   - a codemod replacing the hard-coded colours (about 700 literals) with tokens;
   - the theme follows the system, with a manual switch.
2. **Shell:** a labelled, collapsible sidebar; page headers; a status bar (container engine, model backend, running
   jobs, theme).
3. **Screens:** Home as a workbench (Ask bar, recent work list, suggestions and templates as lists), Canvas (nodes,
   palette, inspector), Packs, Library and Blocks, Data, dialogs.
4. **Icons:** lucide glyphs instead of emoji for node families and packs; no sparkle icons.
5. **Command palette** (Ctrl/⌘ K): pages, datasets, pipelines, templates, and Ask.
6. **Charts:** the Okabe-Ito categorical palette and viridis for sequential scales.
7. **React Bits:** only information-bearing components (an animated activity list, a job step indicator), restyled to
   the tokens.

**Checks:** typecheck and lint; a web-check of every page in both themes (text, console errors, screenshots); and
contrast of the token pairs, already checked.

**Status (2026-10-05):** steps 1–6 done, and step 7 for the activity list; the job step indicator is not done.
- Every page uses `PageHeader`.
- Every modal uses `ui/Dialog`.
- Back buttons and emoji are gone, as is the globe's glow halo.
- Two dead controls were removed: the grid assistant's "Run in Sandbox" and the plugin page's "Pull Model".
- The profile no longer promises a Clerk/Supabase sync that doesn't exist.
- A one-point line or area chart now draws as a bar.
- `/api/plugins/list` reports the folder name as each plugin's `id`.
- Typecheck is clean; lint has 0 errors.
- web-check covered all 10 pages in light and dark: no failed requests. The console shows only library warnings (React
  Flow on the hidden canvas, three.js texture parameters).
- IBM Plex still loads from Google Fonts. Bundling it locally (`@fontsource`) needs an install.

## 16. Canvas assistant, papers to pipelines, user templates (approved 2026-10-05)

**Why:** the user wants to build pipelines on the Canvas from a prompt or a dropped paper, talk to an assistant about the
open pipeline, see real progress while it is built, and keep good pipelines as reusable templates. Until now Ask lived
only on Home (one question, one pipeline, no conversation), papers became pipelines only through their code (Library →
block), and templates came only from packs.

**Plan:**
1. **Assistant backend** (`services/flow/assist.py`, `/api/assist`):
   - a conversation per canvas: each message carries the current graph;
   - the model (agy first: `llm.complete(prefer="agy")`, then the usual fallbacks) returns a reply and, when asked to
     change something, the complete updated plan, keeping the ids of nodes it leaves alone;
   - the host checks the plan with Ask's `check()`, extended to keep existing ids and to allow every node type (the
     user applies and runs it);
   - when every node is a built-in table node and its sources are set, the host test-runs the pipeline and repairs it
     from the engine's errors (at most twice), as Ask does. Pack tools, paper blocks, LLM and side-effect nodes are
     never run by the assistant;
   - the reply lists added, changed and removed nodes.
   - The model sees the node catalog, the canvas graph and the dataset schemas, the same as Ask (DECISION-014).
2. **Progress:**
   - each turn records stages: reading, planning (with agy), checking, test run, fixing, with timings;
   - the test run reports nodes done of total.
   - The Canvas shows them in a step indicator. Planning shows elapsed time only, since the model reports no
     progress, so no invented percentage.
   - New nodes are then placed one at a time, "Placing node k of N", with edges appearing as both ends exist. An Undo
     restores the canvas as it was before the change.
3. **Papers:**
   - dropping a PDF or a paper link on the Canvas, or attaching a Library paper in the assistant, starts or reuses a
     Library intake;
   - "Build a pipeline from its methods" waits for intake to find the paper text. Intake now saves its source text
     next to the job. The assistant then plans a pipeline of catalog nodes that applies the paper's analysis to the
     chosen datasets, with dataset inputs left empty when none fits, and lists the steps no node can do;
   - "Use its code as a block" opens the intake in the Library (the existing route).
4. **User templates:**
   - "Save as template" on the Canvas proposes template inputs from the graph: datasets and folders, and the column
     parameters downstream of each dataset;
   - number, choice and text parameters are offered unticked;
   - templates are stored in `data/packs/templates/` with ids `my.<name>`. They are listed under "My templates" in the
     Templates dialog, can be deleted there, and use the same readiness check as pack templates.

**Checks:** backend tests with a scripted model (turn, keep ids, diff, repair, paper text, template inference and
round trip); typecheck and lint; a live agy turn on sample data and a live paper turn; a browser check of the panel,
progress and placement in both themes.

**Status (2026-10-05): done.** DECISION-021.
- 14 new tests pass, plus the existing Ask, flow, packs and intake suites (186).
- Typecheck is clean and lint has 0 errors.
- Live agy turns worked: build, change, question, and the lme4 paper on the sleep data.
- The browser check passed in both themes: panel, progress steps, node-by-node placement, Undo, paper drop dialog,
  Save as template, and My templates.

## 17. Methods from papers become nodes (approved 2026-10-05)

**Why:** many papers describe a method (a formula, an estimator or algorithm, a physical model, a way to fine-tune a
network) without releasing code. The Library needs code; the Canvas assistant can only connect existing nodes and
lists such methods as gaps. The user asked to turn these methods into nodes: formulas, algorithms and physics models
first, with checks; AI fine-tuning methods too, but not tested, with a warning that this computer may not handle them.

**Plan:**
1. **Extract** (`services/packs/methods.py`, agy first): from the text intake read (§16), the model describes one method:
   - its kind (formula, algorithm, physics, ml_training);
   - its equations (LaTeX copied from the paper, with labels and symbol meanings);
   - its inputs, parameters, outputs and assumptions;
   - test cases with answers known without running it.
2. **Test cases:**
   - **From the paper:** worked examples, table rows, reported numbers. Each must quote the paper verbatim; the quote
     is checked against the paper text, and the expected numbers must appear in it. A test that fails either check is
     dropped, or kept only as an ordinary check.
   - **Special cases** that follow from the paper's equations.
   - **Invariants:** value ranges, row counts.
   - fine-tuning methods get no tests.
3. **Implement:** the model writes a pack tool (manifest, `main.py` on the `are_io` contract, and an equation-to-code
   map).
   - Formulas, algorithms and physics run on the medical pack's `medical-core` runtime (numpy, SciPy, statsmodels,
     scikit-learn): no download.
   - Fine-tuning methods run on `clinical-nlp` (PyTorch and Transformers on CPU, small bundled models).
   - The registry learns cross-pack runtime references (`<pack>/<runtime>`).
4. **Check in the sandbox:** the imports, then the tests, with up to two repairs from the failures, the same loop as
   tailoring.
   - Trust: **Reproduced** when every kept test passes and at least one comes from the paper with a verified quote;
     **Tested** when they pass without one; **Untested** for fine-tuning methods. The untested label comes with a
     warning that training may be too heavy for this computer (CPU-only sandbox, 4 GB GPU).
5. **Review:** the method's equations next to the code that implements them, every test with its source, the code and
   the warnings. Approving installs the tool into a **My methods** pack (`packs/methods/`, tools in
   `data/packs/variants/methods/`). From there it is a Canvas node, can be tailored and is used by the assistant.
6. **Entry points:**
   - a third choice when a paper is dropped on the Canvas;
   - "Implement as a node" on each gap the assistant lists;
   - "Implement a method" on the My methods pack page;
   - "Implement its method" on a Library paper.

**Checks:** backend tests with a scripted model and a fake sandbox (quote check, number check, test files, repair,
trust, ml_training without tests, approval, cross-pack runtime); typecheck and lint; live runs with agy on a formula
paper, an algorithm paper and a physics paper; a browser check of the review dialog in both themes.

**Status (2026-10-05): done.** DECISION-022.
- 8 method tests pass, plus the packs, flow and intake suites. Typecheck is clean and lint has 0 errors.
- Live runs:
  - SIR model: Tested (5 of 5); the installed node matches an independent integration;
  - h-index: Tested (8 of 8, after one repair);
  - LoRA: Untested, with the warning.
- The review dialog was checked in both themes.
- Fixed on the way: old-style arXiv ids in intake, empty test tables, and tests whose expected values only repeat their
  inputs (they no longer count as the paper's result).

## 18. A dropped paper: existing nodes first, then the missing steps, placed in the pipeline (approved 2026-10-05)

**Why:** the user asked that a dropped paper first be built from existing nodes and that only the steps no node can do
be implemented, then placed and connected in the pipeline. Until now the user had to start each missing step by hand,
approved nodes were not connected, and "Implement its method" wrote new code even when a node already did the job.

**Plan:**
1. **Existing nodes first:** unchanged. The assistant builds the paper's analysis from catalog nodes and lists the gaps.
2. **Gaps start automatically:** a paper turn with gaps starts one method job per gap, at most four, focused on that
   step (`Turn.gap_jobs`). The Canvas panel shows each one: describing, writing, checking, ready for review, installed.
3. **Covered steps are not rewritten:** the method job first sees the node catalog. When an existing node or pack tool
   already does the step, the job stops as "covered" and names the node; nothing is written.
4. **The user still approves** every new node in the review dialog.
5. **Placed and connected:** when a gap's node is installed (or found to be covered), the panel sends the assistant a
   follow-up turn to insert that node where the step belongs and connect it (`Turn.for_job`, so it happens once). The
   Canvas reloads its catalog for node types installed after it opened, then places the node with the usual
   step-by-step placement and Undo.
6. **"Implement its method"** on a dropped paper also checks the catalog first and says when a node already does it.

**Checks:** backend tests (covered method, gap jobs started and recorded, follow-up turn recorded once); typecheck and
lint; a live run with a paper whose analysis has gaps; a browser check of the gap list, review, and automatic
placement.

**Status (2026-10-05): done.** DECISION-023.
- 202 backend tests pass. Typecheck is clean and lint has 0 errors.
- Live run with the lme4 paper:
  - existing nodes first;
  - two missing steps implemented and Tested;
  - the approved profile-interval node was placed and connected automatically, and its intervals equal lme4's
    `confint` to three decimals.

## 19. Find data and papers online (approved 2026-10-05)

**Why:** the user asked that agy's web search find datasets and papers for them: listed with their source, and
ready to download, add to ARE or drag onto the Canvas, instead of the user searching by hand.

**Plan:**
1. **Search** (`services/intake/finder.py`, `/api/find`): a find job runs a read-only agy agent (`are-web-finder`:
   `search_web`, `read_url_content`, `finish`) on what the user describes. Its budget is at most 4 searches and 6
   pages; it may read only the paper-research sites plus 16 data sites, which are added to agy's `read_url` allow
   rules by `tools/agy_allow_research.py` (approved by the user 2026-10-05).
   - Datasets come back as: title, what it contains, site, landing page, direct file link, format, licence as
     stated, a quote from the landing page, and whether a sign-in is needed.
   - Papers come back as: title, authors, year, link, and a quote from the abstract.
2. **The host checks every result** (agy's answers are untrusted):
   - it fetches the landing page itself (allowed sites only, redirects followed by hand, no private addresses);
   - it marks the result verified only when the quote and the file link are on that page;
   - it asks the file's server for its type and size (HEAD request, https and public addresses only), and rejects
     web pages posing as data files;
   - papers must be on a paper site.
   - The job's stages are searching, then checking n of m (shown with the step indicator).
3. **Actions** (nothing is downloaded without a click):
   - **datasets:** add to ARE (the existing URL import and its size limit; the host re-checks the address),
     download to the computer, open the page, or drag onto the Canvas (imported, then a Dataset node at the drop
     point). Zip archives and sign-in datasets are listed but are not imported directly.
   - **papers:** open in the Library (starts intake), or drag onto the Canvas (the §18 paper flow).
4. **UI:**
   - "Find online" on the Data page (datasets) and the Library (papers);
   - a "Find online" tab in the Canvas palette, whose results can be dragged onto the canvas.

**Checks:** backend tests with a scripted agent and fake fetchers (verification, rejected HTML, size limits, private
addresses, import); typecheck and lint; live searches for a dataset and a paper; a browser check of the panels and
the drag onto the canvas.

**Status (2026-10-05): done.** DECISION-024.
- 14 finder tests pass; the flow, packs and intake suites pass (216). Typecheck is clean and lint has 0 errors.
- agy's read rules for the data sites were applied, after a backup.
- Live: a dataset search (OWID verified and imported, 21,565 rows) and a paper search (lme4 verified), about 2 minutes
  each.
- Dragging a found dataset onto the canvas placed a Dataset node.
- The panels were checked in both themes.

## 20. Reconnect the similarity map and reports (approved 2026-10-05)

**Why:** the similarity layout (embeddings, UMAP, LanceDB, the toggle) and the report generator (Jinja2 templates,
citation tracker) were built in v2. They lost their way into the app when the old canvas and orchestrator were removed.
Two problems with what is left:
- the report renderer writes a fixed "Environmental Impact Assessment" title and NDVI/EPA methodology into every report;
- the embedder falls back to word-hashing without saying so.

**Plan:**
1. **Map** (`services/embeddings/workspace_map.py`, `/api/map`; a "Map" page): the similarity layout as a lens on the
   user's own material, not the core.
   - **Items:** datasets (name, description, tags, columns and sample values), Library papers (title, abstract, the
     Method Card's task) and saved pipelines (name, node labels, the datasets they read).
   - **Embedding:** the local `all-MiniLM-L6-v2` (already in the Hugging Face cache; loaded with
     `local_files_only`). Vectors are cached in LanceDB (`data/lancedb`) and redone only when an item's text changes.
     The page says which backend is in use; the word-overlap fallback is labelled as such.
   - **Layout:** UMAP (PCA for few items) places the items. Edges join items above a similarity threshold the user
     sets, and each edge shows the words its two items share.
   - **Toggle (§4A.1):** a global switch, and "leave out of the map" for any item, so it is never embedded.
   - **UI:** filters by kind; an item panel with its nearest neighbours; open the item in its page.
2. **Reports** (`services/reports/pipeline_report.py`, `/api/reports`; a "Report" button on the Canvas and in Ask
   results).
   - **Built from a pipeline and its last run:**
     - data sources: rows, columns, source, tags;
     - methods: each node in run order, its settings, and for pack tools, paper blocks and methods their trust level
       and references;
     - results: the output nodes' tables (first rows) and charts (drawn with matplotlib from the chart's own data);
     - an optional summary, such as an Ask answer and its caveats.
   - **Citations:** every section cites the canvas nodes it came from (the existing citation tracker).
   - **Templates:** Jinja2 in the sandboxed environment. Built-in templates, plus the `report_templates/` of installed
     plugins (the v2 placeholders `executive_summary`, `methodology`, `findings_table`, `source_citations` still work).
     The fixed EIA text is removed.
   - **Output:** Markdown, HTML (via markdown-it, charts embedded) and Word (python-docx, real tables and images).
     Printing the HTML gives a PDF.
3. **Guide:** `docs/CODEBASE_GUIDE.md` is rewritten to describe the app as it is: live, built but not connected,
   and planned.

**Checks:** backend tests (map items, embedding cache and skip, projection, threshold and edge terms, report sections
and citations, plugin templates and legacy placeholders, exports); typecheck and lint; a live map of the workspace and
a live report from a pipeline run; a browser check of the Map page and the report dialog in both themes.

**Status (2026-10-05): done.** DECISION-025.

## 21. Refinement and the remaining roadmap (approved 2026-10-07)

**Why:** the First Review promised that Review 2 brings the visual modules up to the Canvas's standard, and an
audit listed what is still missing. Items are done in this order, one commit each; an item that needs approval
stops at a proposal (CONTRIBUTING.md §2, or a package install).

1. **Globe.** Several layers at once: datasets with coordinates and pipeline outputs (a run's table with
   latitude/longitude). A time slider (and play) when a layer has a date column. A legend for colour categories and
   the height scale. Selecting points by dragging a box lists them and can save them as a dataset. The state code
   no longer copies props in effects.
2. **Dashboards.** Click a bar, slice or point to filter the whole board by that value (cross-filtering, shown as
   removable chips). Widgets can be resized and moved on the grid. "Report" makes a report of the board: each widget's
   chart (drawn from its own rows) and table, with the filters in force.
3. **Authoring and Grid.** Authoring gains box plots and heatmaps, and its field list uses the same search and
   column badges as the Canvas. The Grid already saves edits back; it gains the dataset picker's search.
4. **Job step indicator.** Builds and block wrapping in the Library show their stages with the same `Stepper` as
   the assistant and Find online.
5. **Export file download.** The Export file node's path becomes optional: without one, the file is kept in the run's
   output and can be downloaded from the node (needed through a tunnel).
6. **run.sh** matches run.ps1: a Python with the backend's packages, dependency checks, backend first.
7. **A built app for remote use.** `npm run build` output is served by the backend at `/` when present, with the
   tunnel password gate also enforced by the backend; `tunnel.ps1 -Built` tunnels to it.
8. **Report details for paper blocks:** the commit, the weights' fingerprints and the licences.
9. **Connect what is built:** plugin knowledge banks listed in the Library and placed on the Map; pack-script search
   in the command palette. The Superset panel stays unconnected (it needs a Superset server; noted in the guide).
10. **Intake accuracy:** rerun the 20-paper pilot, study the misses and fix the extraction; target at least 18/20.
11. **Two pilot builds:** a patch for SatMAE and an allowlist entry for hls-foundation-os, as proposals (sandbox).
12. **Stronger block checks:** L2 (the paper's reported metric on the paper's own evaluation data, where it is
    available and small enough), a domain-shift check (the block on a second dataset, results compared), and a
    spot-check (a few outputs shown side by side with inputs for the user to confirm).
13. **P5, P6, F6** (§6, §12): research objects and lenses; registry sharing (needs decision D6); sector plugins.
    Planned in detail before they start, as they are new subsystems.

**Checks:** tests for each backend change; typecheck and lint; the pages in the browser in both themes.

**Status (2026-10-08):** steps 1–10 and 12 done, one commit each: Globe layers, time and selection; Dashboards
cross-filters, drag layout and report; Authoring box plots, heatmaps and field search; job stages in the Library;
Export file download; run.sh; the built app behind the tunnel gate; paper-block details in reports; knowledge banks,
pack tools and references connected; the intake pilot at 18/20 (target met); L2, domain-shift and spot-check. Step 11
is two proposals awaiting approval (`docs/proposals/2026-10-08-*.diff`). Step 13 is planned in §22 and waits on the
decisions listed there.

## 22. P5, P6 and F6: detailed plan (2026-10-08, needs decisions before work starts)

These are new subsystems. Each is planned here; none starts until its open decisions are made and its new packages
approved. Shared types already exist for objects (`packages/types/src/object.ts` ↔ `are_types/objects.py`).

### 22.1 P5: research objects and lenses (§5)

**What the user gets.** An **Investigate** page: things they study (a site, a facility, a scan, a protein) as
objects with properties and links; every property says where it came from; each object offers the blocks, tools and
connectors that can run on it ("actions"); results are written back with their provenance; lenses show the objects
(globe, scan, molecule, graph, table, timeline).

**Slices, in order (each ends with tests and a browser check):**
1. **Object store** (`services/objects/`, decision D3: SQLite recommended). Tables: objects, properties (value, type,
   provenance), links. API `/api/objects` (create, get, list by type, link, history of a property). Core types from
   `object.ts`; plugin-declared types later (manifest v3 `object_types`, a plugin-SDK change, needs approval).
2. **Objects from what exists.** "Make an object" from a dataset row (a site from lat/lon, a facility from an
   address), from a Library paper (Document), from a scan folder (Study). Provenance `import`.
3. **Actions by type matching.** For an object, list what can run on it: a block or pack tool whose inputs its
   properties can fill, directly or through a converter or a connector. Bounded graph search, as the Canvas assistant
   does for nodes; the model only ranks what the search found. Running an action makes a Canvas run; its outputs come
   back as properties or linked objects with `block_run` provenance.
4. **Investigate page.** Object list and detail (properties with their provenance, links, actions, history); the
   Graph lens (React Flow, already installed) and the Table lens (the Grid); the Timeline lens (new, no new packages).
5. **Lenses that need new packages:** the Globe lens on objects (decision D4: keep the three.js globe already built,
   or MapLibre GL + deck.gl), the Scan lens (NiiVue, for CT/MR volumes and masks) and the Molecule lens (Mol*, for
   PDB/mmCIF). Each is an install that needs your approval.
6. **Demos 1–3 (§5)** end to end; demo 1 and 3 need the EO plugin (22.3).

**Acceptance:** an object created from a dataset row runs a pack tool and a paper block as actions; every property it
gains names its run; the Investigate page shows it on the graph and table lenses; object and provenance unit tests;
the planner's search is tested with fixtures.

### 22.2 P6: registry sharing (§6, decision D6)

**Today:** blocks live in a local registry (`data/blocks/registry/`), each with its manifest, adapter, verification
and lockfile; reports name the commit, image, adapter hash and weight fingerprints (§21.8).

**Plan (once D6 is decided):**
1. **Package format:** a block bundle (manifest, adapter, Method Card, verification, lockfile, weight fingerprints;
   not the image, which is rebuilt from the pinned commit, and not the weights, fetched from their sources and
   checked against the fingerprints).
2. **Signing:** each bundle signed with the publisher's key (ed25519); the index lists bundle hashes; install checks
   the signature and the hash, then rebuilds and re-verifies locally (L0/L1) before the block is usable. Trust shown
   as "verified here", never copied from the publisher.
3. **Index:** depends on D6: a GitHub repository holding the index (cheapest; publishing by pull request), or a
   self-hosted service. Publishing rights follow from that choice.
4. **UI:** a "Shared blocks" tab in the Library: search the index, install (with the rebuild), publish your own.

**Acceptance:** tamper tests (changed adapter, changed manifest, wrong signature: install refused); an installed
block re-verifies before use; publish → install round trip between two data folders.

**Decision D6 needed:** where the shared index lives (GitHub-backed index recommended; self-hosted; or stay
local-only for now) and who may publish (only you; people you add; anyone with review).

### 22.3 F6: sector plugins (§12)

Built as plugins on the existing engine (packs for tools and templates, plugins for knowledge banks and connectors),
one at a time:
1. **Earth observation:** STAC scene search (Microsoft Planetary Computer or Earth Search) for an area and date range,
   Sentinel-2 / Landsat scenes as `Raster` inputs, cloud filtering, band maths (NDVI) and change detection as nodes;
   the canopy and tree-crown blocks run on the result. New Python packages (pystac-client, rasterio is already in
   the block images) and the catalog hosts as network sources: approval needed. Data sent: only the area and dates.
2. **Medical viewers:** the Scan lens (NiiVue) and DICOM → NIfTI conversion (dcm2niix as a pack runtime). Research use
   only, as §11 says.
3. **Public social sources and product sourcing:** only what demo 3 needs (a product page → its manufacturer →
   facility → site), with public sources and their terms; no personal data collected.

**Acceptance:** per plugin: its nodes pass golden tests, and its demo runs end to end on real public data.

### 22.4 Decisions and approvals before 22.1–22.3 start
| # | Needed for | Choice |
|---|---|---|
| D3 | P5 slice 1 | Object store: SQLite (recommended) or DuckDB. **Decided 2026-10-08: SQLite** |
| D4 | P5 slice 5 | Globe lens: reuse the three.js globe (no new package) or MapLibre GL + deck.gl. **Decided 2026-10-08: MapLibre GL + deck.gl** (§10's recommendation) |
| D6 | P6 | Shared index: GitHub-backed (recommended), self-hosted, or local-only for now; who may publish. **Decided 2026-10-08: a GitHub-backed index; only you publish** (others install, and every install rebuilds and re-verifies) |
| Installs | P5 slice 5, F6 | NiiVue, Mol*, (MapLibre GL + deck.gl if D4), pystac-client, dcm2niix runtime |
| Plugin SDK | P5 slice 1 (plugin types) | manifest v3 `object_types` in `packages/plugin-sdk/validator.py` (CONTRIBUTING.md §2) |

**Approved 2026-10-08:** both §21.11 proposals (applied in 03b9da8) and the recommended decisions D3, D4 and D6 above.
P5 starts with slices 1–4 (no new packages); the lens packages are confirmed before they are installed.

**Status (2026-10-08, evening):**
- **P5** slices 1–5 done: the object store (SQLite), actions by type matching with connectors, the Investigate page,
  and the Globe (MapLibre GL + deck.gl, OpenFreeMap tiles), Scan (NiiVue) and Molecule (Mol*) lenses. Slice 6 (the
  three demos): demo 1 runs as far as satellite previews feeding image blocks (Sentinel-2 at 10 m is too coarse for
  tree-crown blocks), and since 2026-10-30 NDVI and its change over the site (below); demo 2: an uploaded CT is offered
  TotalSegmentator and the other Volume tools (not yet run on a real CT; the check used a synthetic volume); demo 3 needs the product-sourcing plugin (F6 step 3).
- **P6** done: signed bundles, a GitHub-backed index you create (e.g. github.com/zyrus-sky/are-blocks), installs that
  rebuild and verify here. Blocks wrapped before builds were recorded take their weight sources from the paper's
  intake, which can list more weights than the original build used.
- **F6** step 1 done: STAC scene search (Earth Search) with previews, as Canvas nodes and an object connector.
  Step 1 band maths (2026-10-30, rasterio approved): **Index over a site** and **Change over a site** (NDVI, NDWI,
  NDMI, NBR) read only the site's window of each Sentinel-2 band over HTTPS, mask clouds with the scene
  classification, and give a time series or a before/after comparison (mean change, share and hectares fallen or
  risen) with GeoTIFFs; also Site connectors. Live on the Tapajós (−3.47, −55.03), Aug–Sep 2026: NDVI 0.79–0.86 on
  clear scenes; 0.86 → 0.81, 0.76 ha fell by more than 0.1. Some scenes' files are already harmonised although the
  catalogue lists the −0.1 offset; the node detects this per scene from the stored values and says so in its log.
  Landsat band files are requester-pays, so band maths is Sentinel-2 only.
  The Globe lens drapes them over the site (2026-10-30): Before / After / Change, or a date of an index series, on
  fixed colour scales with a legend (`services/objects/rasters.py`, `/api/objects/{id}/rasters`). Demo 1 now runs
  site → Sentinel-2 → change → globe; the canopy paper block on the scenes is still to add.
  Next: dcm2niix as a pack runtime; the sourcing plugin.
- **§21.11:** both proposals applied; the live builds found two bugs in them, fixed (286b1e7).
