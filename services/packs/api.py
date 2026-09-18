"""HTTP API for domain packs and templates (§13)."""

from __future__ import annotations

import tempfile
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from services.data.api import require_client
from services.packs import methods, tailor, user_templates
from services.packs.jobs import PackJob, get_jobs
from services.packs.registry import Pack, get_registry
from services.packs.tailor import TailorJob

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
                         "requirements": rt.spec.requirements, "language": rt.spec.language, "r_packages": rt.spec.r_packages,
                         "cran_snapshot": rt.spec.cran_snapshot if rt.spec.language == "r" else None,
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
                      "tags": t.spec.tags, "trust": reg.tool_trust(t), "tests": st.get("cases", []), "tested_at": st.get("updated_at"),
                      "origin": t.origin})
    return {**p.spec.model_dump(), "runtimes": runtimes, "tools": tools, "errors": p.errors, "third_party": p.third_party,
            "source": p.source, "playbook_enabled": reg.playbook_enabled(p),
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


# ─── third-party packs: install from a ZIP or GitHub, uninstall ──────────────

def _install(fn) -> dict:
    from services.orchestrator.plugin_install import PluginInstallError
    try:
        with tempfile.TemporaryDirectory() as tmp:
            pack = fn(Path(tmp))
    except PluginInstallError as e:
        raise HTTPException(e.status_code, e.detail) from e
    return _summary(pack)


@router.post("/api/packs/install/zip", dependencies=[Depends(require_client)])
async def install_pack_zip(request: Request, name: str = "upload.zip") -> dict:
    from services.packs import install
    body = await request.body()
    return _install(lambda tmp: install.install_from_zip_bytes(body, get_registry(), tmp, name))


class GitHubInstall(BaseModel):
    url: str


@router.post("/api/packs/install/github", dependencies=[Depends(require_client)])
def install_pack_github(req: GitHubInstall) -> dict:
    from services.packs import install
    return _install(lambda tmp: install.install_from_github(req.url, get_registry(), tmp))


@router.delete("/api/packs/{pack_id}", dependencies=[Depends(require_client)])
def uninstall_pack(pack_id: str) -> dict:
    from services.orchestrator.plugin_install import PluginInstallError
    from services.packs import install
    try:
        install.uninstall(pack_id, get_registry())
    except PluginInstallError as e:
        raise HTTPException(e.status_code, e.detail) from e
    return {"uninstalled": pack_id}


class PlaybookSetting(BaseModel):
    enabled: bool


@router.post("/api/packs/{pack_id}/playbook", dependencies=[Depends(require_client)])
def set_playbook(pack_id: str, req: PlaybookSetting) -> dict:
    p = _pack(pack_id)
    get_registry().set_playbook_enabled(p, req.enabled)
    return {"pack": pack_id, "playbook_enabled": get_registry().playbook_enabled(p)}


# ─── tools: code, tailoring (agent-proposed copies the user approves) ────────

def _tool(key: str):
    t = get_registry().tool(key)
    if not t:
        raise HTTPException(404, "tool not found")
    return t


@router.get("/api/packs/tools/{key}/code")
def tool_code(key: str) -> dict:
    """The tool's files (manifest, code, test cases) and the pack's helper modules, for reading and reuse."""
    t = _tool(key)
    files = {f.relative_to(t.folder).as_posix(): f.read_text(encoding="utf-8", errors="replace")
             for f in sorted(t.folder.rglob("*")) if f.is_file() and f.suffix in (".py", ".json", ".r", ".R", ".md") and "__pycache__" not in f.parts}
    lib = {f"lib/{f.name}": f.read_text(encoding="utf-8") for f in sorted(t.lib.glob("*.py"))} if t.lib else {}
    return {"key": t.key, "files": files, "lib": lib, "origin": t.origin}


class TailorStart(BaseModel):
    request: str


@router.post("/api/packs/tools/{key}/tailor", response_model=TailorJob, status_code=202, dependencies=[Depends(require_client)])
def tailor_tool(key: str, req: TailorStart) -> TailorJob:
    _tool(key)
    try:
        return tailor.get_store().submit(key, req.request)
    except tailor.TailorError as e:
        raise HTTPException(400, str(e)) from e


@router.delete("/api/packs/tools/{key}", dependencies=[Depends(require_client)])
def remove_tailored(key: str) -> dict:
    _tool(key)
    try:
        tailor.get_store().remove_variant(key)
    except tailor.TailorError as e:
        raise HTTPException(400, str(e)) from e
    return {"removed": key}


@router.get("/api/packs/tailor", response_model=list[TailorJob])
def list_tailor_jobs(limit: int = 30, tool: str | None = None) -> list[TailorJob]:
    return tailor.get_store().list(min(max(limit, 1), 200), tool)


@router.get("/api/packs/tailor/{job_id}", response_model=TailorJob)
def get_tailor_job(job_id: str) -> TailorJob:
    j = tailor.get_store().get(job_id)
    if not j:
        raise HTTPException(404, "job not found")
    return j


@router.post("/api/packs/tailor/{job_id}/{decision}", response_model=TailorJob, dependencies=[Depends(require_client)])
def review_tailor_job(job_id: str, decision: str) -> TailorJob:
    store = tailor.get_store()
    if decision not in ("approve", "reject"):
        raise HTTPException(404, "unknown decision")
    try:
        return store.approve(job_id) if decision == "approve" else store.reject(job_id)
    except KeyError as e:
        raise HTTPException(404, "job not found") from e
    except tailor.TailorError as e:
        raise HTTPException(409, str(e)) from e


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


def _mine(t) -> dict:
    return {"pack": user_templates.PACK["id"], "pack_name": user_templates.PACK["name"], "icon": "", "editable": True}


@router.get("/api/templates")
def list_templates() -> list[dict]:
    packs = [{**t.model_dump(exclude={"graph"}), "pack": p.spec.id, "pack_name": p.spec.name, "icon": p.spec.icon,
              "editable": False, "nodes": len(t.graph.get("nodes", [])), **_readiness(t)} for p, t in get_registry().templates()]
    mine = [{**t.model_dump(exclude={"graph"}), **_mine(t), "nodes": len(t.graph.get("nodes", [])), **_readiness(t)}
            for t in user_templates.list_all()]
    return mine + packs


@router.get("/api/templates/{template_id}")
def get_template(template_id: str) -> dict:
    if t := user_templates.get(template_id):
        return {**t.model_dump(), **_mine(t), **_readiness(t)}
    for p, t in get_registry().templates():
        if t.id == template_id:
            return {**t.model_dump(), "pack": p.spec.id, "pack_name": p.spec.name, "icon": p.spec.icon, "editable": False,
                    **_readiness(t)}
    raise HTTPException(404, "template not found")


class InferRequest(BaseModel):
    graph: dict


class SaveTemplateRequest(BaseModel):
    name: str
    description: str = ""
    category: str = ""
    graph: dict
    inputs: list[dict]
    answer: list[str] = []


@router.post("/api/templates/infer")
def infer_template_inputs(req: InferRequest) -> list[dict]:
    """Inputs a template made from this pipeline could have (``use``: proposed ticked)."""
    return user_templates.infer_inputs(req.graph)


@router.post("/api/templates", status_code=201, dependencies=[Depends(require_client)])
def save_template(req: SaveTemplateRequest) -> dict:
    try:
        t = user_templates.save(req.name, req.description, req.category, req.graph, req.inputs, req.answer)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return {**t.model_dump(), **_mine(t), **_readiness(t)}


@router.delete("/api/templates/{template_id}", dependencies=[Depends(require_client)])
def delete_template(template_id: str) -> dict:
    if not template_id.startswith(user_templates.PREFIX):
        raise HTTPException(400, "only your own templates can be deleted; pack templates come with their pack")
    if not user_templates.delete(template_id):
        raise HTTPException(404, "template not found")
    return {"deleted": template_id}


# ─── methods from papers (§17) ─────────────────────────────────────────────────

class MethodRequest(BaseModel):
    paper_job: str
    focus: str = ""


@router.post("/api/methods", response_model=methods.MethodJob, status_code=202, dependencies=[Depends(require_client)])
def implement_method(req: MethodRequest) -> methods.MethodJob:
    """Implement a method a paper describes (a Library intake job) as a tool, for review."""
    try:
        return methods.get_store().submit(req.paper_job, req.focus)
    except methods.MethodError as e:
        raise HTTPException(400, str(e)) from e


@router.get("/api/methods", response_model=list[methods.MethodJob])
def list_methods(limit: int = 30) -> list[methods.MethodJob]:
    return methods.get_store().list(min(max(limit, 1), 200))


@router.get("/api/methods/{job_id}", response_model=methods.MethodJob)
def get_method(job_id: str) -> methods.MethodJob:
    job = methods.get_store().get(job_id)
    if not job:
        raise HTTPException(404, "method job not found")
    return job


@router.post("/api/methods/{job_id}/{decision}", response_model=methods.MethodJob, dependencies=[Depends(require_client)])
def review_method(job_id: str, decision: str) -> methods.MethodJob:
    store = methods.get_store()
    try:
        if decision == "approve":
            return store.approve(job_id)
        if decision == "reject":
            return store.reject(job_id)
    except KeyError as e:
        raise HTTPException(404, "method job not found") from e
    except methods.MethodError as e:
        raise HTTPException(409, str(e)) from e
    raise HTTPException(400, "decision must be approve or reject")
