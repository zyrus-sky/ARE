"""ARE Orchestrator — FastAPI HTTP Bridge.

Mounts every service router (datasets, sheets, canvas, Ask, home, paper intake, builds) plus the script library and
plugin endpoints.
"""

import logging
import sys
import os

# Ensure project root is on sys.path so absolute imports work
# regardless of how this file is invoked.
_project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

from fastapi import FastAPI, HTTPException
from fastapi import Request as FastAPIRequest
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

app = FastAPI(title="ARE Orchestrator API", version="0.1.0")

# Only local origins (Vite dev server, Tauri webview) may call the API: it can install
# plugins and delete directories, so any website must not be able to drive it cross-origin.
# Override with ARE_CORS_ORIGINS="https://a.example,https://b.example".
_LOCAL_ORIGIN_RE = r"^(https?://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?|tauri://localhost|https?://tauri\.localhost)$"
_extra_origins = [o.strip() for o in os.environ.get("ARE_CORS_ORIGINS", "").split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_extra_origins,
    allow_origin_regex=_LOCAL_ORIGIN_RE,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
# Requests that came through a Cloudflare tunnel need the stored password (services/orchestrator/webapp.py)
from services.orchestrator.webapp import TunnelGate, mount as mount_built_app
app.add_middleware(TunnelGate)

from services.orchestrator.formula_gen.api import router as formula_router
from services.intake.api import router as intake_router
from services.blocks.api import router as blocks_router
from services.orchestrator.knowledge import router as knowledge_router
from services.objects.api import router as objects_router
from services.registry.api import router as registry_router
from services.data.api import router as data_router
from services.data.workbook_api import router as workbook_router
from services.flow.api import router as flow_router
from services.flow.ask_api import router as ask_router
from services.flow.assist_api import router as assist_router
from services.intake.find_api import router as find_router
from services.embeddings.map_api import router as map_router
from services.reports.api import router as reports_router
from services.orchestrator.home_api import router as home_router
from services.packs.api import router as packs_router

app.include_router(formula_router)
app.include_router(intake_router)
app.include_router(blocks_router)
app.include_router(data_router)
app.include_router(workbook_router)
app.include_router(flow_router)
app.include_router(ask_router)
app.include_router(assist_router)
app.include_router(find_router)
app.include_router(map_router)
app.include_router(reports_router)
app.include_router(home_router)
app.include_router(packs_router)
app.include_router(knowledge_router)
app.include_router(objects_router)
app.include_router(registry_router)

@app.get("/api/superset/guest_token")
def get_guest_token(dataset_id: int = None, dashboard_uuid: str = None):
    """A Superset guest token for an embedded dashboard; 503 when Superset isn't configured or reachable."""
    if not os.environ.get("SUPERSET_BASE_URL"):
        raise HTTPException(status_code=503, detail="Superset is not configured (set SUPERSET_BASE_URL)")
    try:
        from services.superset.guest_token import mint_guest_token
        return {"token": mint_guest_token(dataset_id or 1)}
    except Exception as e:
        logging.warning("Superset guest token mint failed: %s", e)
        raise HTTPException(status_code=503, detail=f"Superset is not reachable: {e}") from e

from pathlib import Path

# Dataset endpoints (/api/datasets, /api/query and the older /api/data/*) live in services/data/api.py

# ─── Script Library & RAG Endpoints ───────────────────────────────────────────

try:
    from services.embeddings.script_indexer import (
        search_scripts as _search_scripts,
        collect_scripts as _collect_scripts,
        index_scripts as _index_scripts,
    )
    _SCRIPT_INDEXER_AVAILABLE = True
except ImportError:
    _SCRIPT_INDEXER_AVAILABLE = False
    logging.warning("script_indexer not available — script endpoints will use fallback keyword search")


class ScriptSearchRequest(BaseModel):
    query: str
    k: int = 5
    sector: str | None = None


@app.post("/api/scripts/search")
def search_scripts_endpoint(req: ScriptSearchRequest):
    """Semantic RAG search over the script library. Returns top-k matching scripts."""
    if not _SCRIPT_INDEXER_AVAILABLE:
        raise HTTPException(status_code=503, detail="Script indexer not available")
    try:
        results = _search_scripts(req.query, k=req.k, sector=req.sector)
        return {"query": req.query, "results": results, "count": len(results)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/scripts/list")
def list_scripts(sector: str | None = None):
    """List all scripts in the library, optionally filtered by sector."""
    if not _SCRIPT_INDEXER_AVAILABLE:
        return {"scripts": [], "count": 0, "warning": "script_indexer not available"}
    scripts = _collect_scripts()
    if sector:
        scripts = [s for s in scripts if s["sector"] == sector]
    # Strip source_preview for the list endpoint (keep it lean)
    return {
        "scripts": [
            {k: v for k, v in s.items() if k != "source_preview"}
            for s in scripts
        ],
        "count": len(scripts),
    }


@app.get("/api/scripts/{script_id:path}/content")
def get_script_content(script_id: str):
    """Return full source code for a script identified by sector/filename."""
    script_path = Path(_project_root) / "script_library" / script_id
    if not script_path.exists():
        raise HTTPException(status_code=404, detail=f"Script '{script_id}' not found at {script_path}")
    try:
        source = script_path.read_text(encoding="utf-8")
        return {
            "id":       script_id,
            "source":   source,
            "language": "R" if script_path.suffix == ".R" else "python",
            "size":     len(source),
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/scripts/index")
def trigger_index(rebuild: bool = False):
    """Trigger a (re-)index of the script_library/. Use rebuild=true to drop and recreate."""
    if not _SCRIPT_INDEXER_AVAILABLE:
        raise HTTPException(status_code=503, detail="script_indexer not available")
    try:
        _index_scripts(force_rebuild=rebuild)
        scripts = _collect_scripts()
        return {"status": "ok", "indexed": len(scripts), "rebuild": rebuild}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ─── Plugin Management Endpoints ──────────────────────────────────────────────

import tempfile

from services.orchestrator import plugin_install
from services.orchestrator.plugin_install import PluginInstallError

PLUGINS_DIR = Path(_project_root) / "plugins"


@app.get("/api/plugins/list")
def list_plugins():
    """List all installed plugins with their manifest metadata."""
    plugins = []
    if PLUGINS_DIR.exists():
        for p in sorted(PLUGINS_DIR.iterdir()):
            if not p.is_dir():
                continue
            manifest_path = p / "plugin.json"
            if manifest_path.exists():
                try:
                    import json as _json
                    manifest = _json.loads(manifest_path.read_text())
                    script_count = len(list((p / "script_library").rglob("*.py"))) + \
                                   len(list((p / "script_library").rglob("*.R"))) if (p / "script_library").exists() else 0
                    template_count = len(list((p / "templates").glob("*.json"))) if (p / "templates").exists() else 0
                    plugins.append({
                        **manifest,
                        # The folder name is the plugin's identity (uninstall removes that folder); older
                        # manifests carry "plugin_id" or no id at all
                        "id": p.name,
                        "path": str(p),
                        "script_count": script_count,
                        "template_count": template_count,
                        "active": True,
                    })
                except Exception:
                    continue
    return {"plugins": plugins, "count": len(plugins)}


def _plugin_error(e: PluginInstallError) -> HTTPException:
    return HTTPException(status_code=e.status_code, detail=e.detail)


def _reindex_after_install(source: str) -> None:
    if _SCRIPT_INDEXER_AVAILABLE:
        try:
            _index_scripts(force_rebuild=False)
        except Exception as e:
            logging.warning("%s plugin install: re-index failed: %s", source, e)


@app.post("/api/plugins/install/zip")
async def install_plugin_from_zip(request: FastAPIRequest):
    """Install a plugin from an uploaded ZIP file."""
    body = await request.body()
    try:
        with tempfile.TemporaryDirectory() as tmp:
            plugin_id, manifest = plugin_install.install_from_zip_bytes(body, PLUGINS_DIR, Path(tmp))
    except PluginInstallError as e:
        raise _plugin_error(e)
    except Exception as e:
        logging.exception("ZIP plugin install failed")
        raise HTTPException(status_code=500, detail=f"ZIP install failed: {e}")
    _reindex_after_install("ZIP")
    return {"status": "ok", "plugin_id": plugin_id, "manifest": manifest}


@app.post("/api/plugins/install/github")
async def install_plugin_from_github(request: FastAPIRequest):
    """Install a plugin from a public GitHub repo (default branch, or .../tree/<ref>[/<subdir>])."""
    import json as _json
    try:
        data = _json.loads(await request.body())
        url = data.get("url", "") if isinstance(data, dict) else ""
        with tempfile.TemporaryDirectory() as tmp:
            plugin_id, manifest, ref = plugin_install.install_from_github(url, PLUGINS_DIR, Path(tmp))
    except PluginInstallError as e:
        raise _plugin_error(e)
    except ValueError:
        raise HTTPException(status_code=400, detail="Request body must be JSON: {\"url\": ...}")
    except Exception as e:
        logging.exception("GitHub plugin install failed")
        raise HTTPException(status_code=500, detail=f"GitHub install failed: {e}")
    _reindex_after_install("GitHub")
    return {"status": "ok", "plugin_id": plugin_id, "manifest": manifest, "source": url, "ref": ref}


class FolderInstallRequest(BaseModel):
    path: str


@app.post("/api/plugins/install/folder")
def install_plugin_from_folder(req: FolderInstallRequest):
    """Install a plugin from a folder on this machine (the folder must contain plugin.json)."""
    try:
        plugin_id, manifest = plugin_install.install_from_folder(req.path, PLUGINS_DIR)
    except PluginInstallError as e:
        raise _plugin_error(e)
    _reindex_after_install("Folder")
    return {"status": "ok", "plugin_id": plugin_id, "manifest": manifest, "source": req.path}


@app.delete("/api/plugins/{plugin_id}")
def uninstall_plugin(plugin_id: str):
    """Remove a plugin directory."""
    try:
        plugin_install.uninstall(plugin_id, PLUGINS_DIR)
    except PluginInstallError as e:
        raise _plugin_error(e)
    return {"status": "ok", "plugin_id": plugin_id}


# ─── The built app (last: it answers every path no API route took) ────────────
mount_built_app(app)


# ─── Entrypoint ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8000)
