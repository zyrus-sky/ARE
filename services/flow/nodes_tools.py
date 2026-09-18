"""Pack tools on the canvas (§13): every tool of every pack is a node in its pack's category.

Running the node runs the tool's script in the run sandbox on its runtime image (services/packs/tools.py), with the
paper-block adapter contract for inputs, parameters and outputs.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from services.blocks import adapter
from services.flow.core import REGISTRY, Artifact, Ctx, NodeError, NodeSpec, Param, Port
from services.packs.registry import Tool, get_registry

TOOL_PREFIX = "tool:"
PARAM_TYPES = {"int": "integer", "float": "number", "bool": "boolean", "string": "string", "text": "text",
               "enum": "select", "column": "column", "columns": "columns"}


def _param(p, first_table: str) -> Param:
    rng = f" Range {p.min:g}–{p.max:g}." if p.min is not None and p.max is not None else ""
    return Param(p.name, p.label or p.name.replace("_", " "), PARAM_TYPES[p.type], p.default,
                 options=p.choices if p.type == "enum" else None, required=p.required, help=(p.doc + rng).strip(),
                 port=p.port or first_table)


def _runner(key: str):
    def run(ctx: Ctx, inputs: dict[str, Artifact], params: dict[str, Any]) -> dict[str, Artifact]:
        from services.blocks.verify import run_log
        from services.packs import tools
        reg = get_registry()
        tool = reg.tool(key)
        if not tool:
            raise NodeError(f"tool {key} is no longer installed")
        image = reg.runtime_image(tool.pack, tool.spec.runtime)
        if not image:
            raise NodeError(f"the '{tool.spec.runtime}' runtime of the {tool.pack} pack is not built yet: build it on the Packs page")

        def stage(d: Path) -> None:
            for port in tool.spec.inputs:
                art = inputs.get(port.name)
                if art is None:
                    if port.optional:
                        continue
                    raise NodeError(f"connect input '{port.name}' ({port.type})")
                kind = adapter.port_kind(port.type)
                if kind == "table":
                    if art.kind != "table" or not art.path:
                        raise NodeError(f"input '{port.name}' needs a table")
                    adapter.stage_table(d, port.name, Path(art.path))
                elif kind == "files":
                    if art.kind != "files" or not art.path:
                        raise NodeError(f"input '{port.name}' needs files ({port.type})")
                    adapter.stage_files(d, port.name, Path(art.path))
                else:
                    adapter.stage_json(d, port.name, art.value)

        work = ctx.out_dir / "_run"
        r, out = tools.execute(tool, image, {k: v for k, v in params.items() if v is not None}, stage, work)
        text = run_log(r)
        if text:
            ctx.log(text[-3000:])
        if r.status != "ok":
            errors = [line[7:] for line in text.splitlines() if line.startswith("ERROR: ")]
            raise NodeError(errors[-1] if errors else f"the tool {r.status}: {text[-600:] or 'no output'}")
        outputs: dict[str, Artifact] = {}
        try:
            for port in tool.spec.outputs:
                kind = adapter.port_kind(port.type)
                if kind == "table":
                    outputs[port.name] = ctx.write_df(adapter.read_table(out, port.name))
                elif kind == "files":
                    dest = ctx.out_dir / port.name
                    shutil.move(str(adapter.files_folder(out, port.name)), str(dest))
                    outputs[port.name] = ctx.files_artifact(dest, port.type)
                else:
                    outputs[port.name] = Artifact(kind="json", value=adapter.read_json(out, port.name))
        except adapter.OutputMissing as e:
            raise NodeError(str(e)) from e
        finally:
            shutil.rmtree(work, ignore_errors=True)
        return outputs
    return run


def spec_for(tool: Tool, category: str, icon: str, trust: str, image: str | None) -> NodeSpec:
    tables = [p.name for p in tool.spec.inputs if adapter.port_kind(p.type) == "table"]
    refs = " ".join(r.text for r in tool.spec.references[:2])
    o = tool.origin or {}
    origin = (f" Tailored from {o.get('derived_from')}: {o.get('request', '')[:200]}" if o.get("derived_from")
              else f" Implemented from the paper “{o.get('paper', '')[:200]}”." + (f" {o['warning']}" if o.get("warning") else "") if o.get("paper_job")
              else "")
    return NodeSpec(
        id=f"{TOOL_PREFIX}{tool.key}", label=tool.spec.name, category=category,
        description=tool.spec.description + origin + (f" References: {refs}" if refs else ""),
        inputs=[Port(p.name, p.name.replace("_", " "), adapter.port_kind(p.type), p.optional, p.type) for p in tool.spec.inputs],
        outputs=[Port(p.name, p.name.replace("_", " "), adapter.port_kind(p.type), False, p.type) for p in tool.spec.outputs],
        params=[_param(p, tables[0] if tables else "in") for p in tool.spec.params], run=_runner(tool.key), icon=icon,
        version=f"{tool.hash[:16]}|{image or 'unbuilt'}", badge={"trust": trust, "tool": tool.key, **({"tailored_from": o["derived_from"]} if o.get("derived_from") else {}),
                                 **({"from_paper": o.get("paper")} if o.get("paper_job") else {})})


def sync() -> None:
    reg = get_registry()
    for key in [k for k in REGISTRY if k.startswith(TOOL_PREFIX)]:
        REGISTRY.pop(key, None)
    for pack in reg.packs().values():
        for tool in pack.tools.values():
            REGISTRY[f"{TOOL_PREFIX}{tool.key}"] = spec_for(tool, pack.spec.name, pack.spec.icon, reg.tool_trust(tool),
                                                             reg.runtime_image(pack.spec.id, tool.spec.runtime))


get_registry().on_change(sync)
sync()
