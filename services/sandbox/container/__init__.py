"""Container sandbox tier (implementation_plan.md P2, §7; DECISION-010).

- policy.py   what a build may reach (allowlist) and how a run is locked down (pure, unit-tested)
- runtime.py  Docker CLI wrapper
- builder.py  S3: pinned repo → dependencies via allowlisting proxy → weights → pickle scan → image
- runner.py   run phase: no network, read-only root, no capabilities, non-root, resource limits
- tools/      stdlib-only scripts executed *inside* containers (proxy, weight fetcher, pickle scanner)
"""
