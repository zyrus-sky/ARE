"""ARE Superset BI Bridge Service.

Manages the Apache Superset sidecar lifecycle, guest-token minting,
and dataset registration. Superset runs as a Docker Compose sidecar;
this package provides the Python interface from the ARE orchestrator.

Integration point: only the orchestrator calls into this package.
No code here may be called from inside a sandbox session.
"""
