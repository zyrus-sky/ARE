# Contributing to ARE

ARE runs code written by agents and by paper authors against real research data, so a bug can mean a sandbox runs
something it should not. These rules keep that boundary intact. Section numbers are cited across the docs.

## 1. Source of truth
`docs/ARE_architecture.md` is the original spec and `docs/DECISIONS.md` records where the code departs from it. When
a change departs from either, update the document in the same change.

## 2. Changes that need a maintainer's review before they are applied
- anything under `services/sandbox/` (the boundary between untrusted code and the host);
- anything under `packages/plugin-sdk/` (the boundary between third-party plugins and the app);
- what a plugin or pack may access by default (files, network, host functions);
- CI, signing and release configuration;
- a new network host reachable from a sandbox tier.

Propose these as a diff (`docs/proposals/`) with the reason, and wait for review.

## 3. Changes across modules
For a change spanning several modules, or anything at a trust boundary, write the plan in `implementation_plan.md`
first.

## 4. Platform facts
- The canvas keeps a WebGL2 path; WebGPU is not available in every webview.
- R does not compile to WebAssembly: R runs only in the container tier.
- tldraw needs a production licence for shipped use; flag it before adding any tldraw code.

## 5. Tests
- Sandbox-adjacent code: add or extend a test in `tests/sandbox-security/`, not only a happy path.
- Plugin-facing APIs: update `packages/types/` (TypeScript and Python stay in step).
- Before a pull request: `python -m pytest tests services`, `ruff check services tools tests packs`, and in
  `apps/desktop` `npm run typecheck && npm run lint`.

## 6. Stack
- Frontend: React + TypeScript; follow `docs/DESIGN.md`.
- Python: type-hint new code; LanceDB for vectors unless `docs/DECISIONS.md` records why not.
- Telemetry: follow the OpenTelemetry pattern in `telemetry/`.
