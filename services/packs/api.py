"""HTTP API for domain packs and templates (§13)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from services.data.api import require_client
from services.packs.jobs import PackJob, get_jobs
from services.packs.registry import Pack, get_registry

router = APIRouter(tags=["packs"])


def _pack(pack_id: str) -> Pack:
    p = get_registry().packs().get(pack_id)
    if not p:
        raise HTTPException(404, "pack not found")
    return p


def _summary(p: Pack) -> dict:
    reg = get_registry()
    runtimes = []
    for rt in p.runtimes.values():
        st = reg.runtime_state(rt)
        runtimes.append({"id": rt.spec.id, "description": rt.spec.description, "models": [m.model_dump() for m in rt.spec.models],
                         "requirements": rt.spec.requirements,
                         "status": st.get("status") if st.get("hash") == rt.hash else ("outdated" if st else "not built"),
                         "image": reg.runtime_image(p.spec.id, rt.spec.id), "built_at": st.get("built_at"),
                         "error": st.get("error"), "duration_s": st.get("duration_s"),
                         "assets": sum(a.get("bytes", 0) for a in (st.get("assets") or {}).values())})
    tools = []
    for t in p.tools.values():
        st = reg.tool_state(t)
        tools.append({"id": t.spec.id, "key": t.key, "name": t.spec.name, "description": t.spec.description, "runtime": t.spec.runtime,
                      "inputs": [x.model_dump() for x in t.spec.inputs], "outputs": [x.model_dump() for x in t.spec.outputs],
                      "params": [x.model_dump() for x in t.spec.params], "references": [x.model_dump() for x in t.spec.references],
                      "tags": t.spec.tags, "trust": reg.tool_trust(t), "tests": st.get("cases", []), "tested_at": st.get("updated_at")})
    return {**p.spec.model_dump(), "runtimes": runtimes, "tools": tools, "errors": p.errors,
            "templates": [{"id": t.id, "name": t.name, "description": t.description} for t in p.templates.values()]}


@router.get("/api/packs")
def list_packs() -> list[dict]:
    return [_summary(p) for p in get_registry().packs().values()]


@router.get("/api/packs/jobs", response_model=list[PackJob])
def list_jobs(limit: int = 30) -> list[PackJob]:
    return get_jobs().list(min(max(limit, 1), 200))


@router.get("/api/packs/jobs/{job_id}", response_model=PackJob)
def get_job(job_id: str) -> PackJob:
    j = get_jobs().get(job_id)
    if not j:
        raise HTTPException(404, "job not found")
    return j


@router.post("/api/packs/reload", dependencies=[Depends(require_client)])
def reload_packs() -> list[dict]:
    get_registry().reload()
    return list_packs()


@router.get("/api/packs/{pack_id}")
def get_pack(pack_id: str) -> dict:
    p = _pack(pack_id)
    return {**_summary(p), "playbook": p.playbook()}


@router.post("/api/packs/{pack_id}/runtimes/{runtime_id}/build", response_model=PackJob, status_code=202,
             dependencies=[Depends(require_client)])
def build_runtime(pack_id: str, runtime_id: str) -> PackJob:
    if runtime_id not in _pack(pack_id).runtimes:
        raise HTTPException(404, "runtime not found")
    return get_jobs().submit("runtime", pack_id, runtime_id)


@router.post("/api/packs/{pack_id}/test", response_model=PackJob, status_code=202, dependencies=[Depends(require_client)])
def test_pack(pack_id: str, tool: str | None = None) -> PackJob:
    p = _pack(pack_id)
    if tool and tool not in p.tools:
        raise HTTPException(404, "tool not found")
    return get_jobs().submit("test", pack_id, tool or "*")


# ─── templates ────────────────────────────────────────────────────────────────

def _readiness(t) -> dict:
    """What a template needs that is not ready yet: unbuilt runtimes, unregistered paper blocks."""
    from services.blocks.registry import get_registry as blocks
    reg = get_registry()
    missing = []
    for n in t.graph.get("nodes", []):
        typ = str(n.get("type", ""))
        if typ.startswith("tool:"):
            tool = reg.tool(typ[5:])
            if not tool:
                missing.append(f"tool {typ[5:]} is not installed")
            elif not reg.runtime_image(tool.pack, tool.spec.runtime):
                missing.append(f"runtime {tool.pack}/{tool.spec.runtime} is not built")
        elif typ.startswith("block:") and not blocks().get(typ[6:]):
            missing.append(f"paper block {typ[6:]} is not registered")
    return {"ready": not missing, "missing": sorted(set(missing))}


@router.get("/api/templates")
def list_templates() -> list[dict]:
    return [{**t.model_dump(exclude={"graph"}), "pack": p.spec.id, "pack_name": p.spec.name, "icon": p.spec.icon,
             "nodes": len(t.graph.get("nodes", [])), **_readiness(t)} for p, t in get_registry().templates()]


@router.get("/api/templates/{template_id}")
def get_template(template_id: str) -> dict:
    for p, t in get_registry().templates():
        if t.id == template_id:
            return {**t.model_dump(), "pack": p.spec.id, "pack_name": p.spec.name, "icon": p.spec.icon, **_readiness(t)}
    raise HTTPException(404, "template not found")
