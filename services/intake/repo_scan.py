"""Static scan of a repository's text files (S1/S2). Uses ``ast`` parsing only — never imports or runs repo code."""

from __future__ import annotations

import ast
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from services.common.are_types import EntryPoint, Evidence, ParamSpec

ENV_FILE_RE = re.compile(
    r"(^|/)(requirements[^/]*\.txt|environment[^/]*\.ya?ml|setup\.py|setup\.cfg|pyproject\.toml|Dockerfile|conda[^/]*\.ya?ml)$",
    re.I,
)
README_RE = re.compile(r"^readme(\.(md|rst|txt))?$", re.I)
ENTRY_NAME_RE = re.compile(r"(infer|predict|demo|inference|segment|detect|run|main|cli|app|test)", re.I)
ENTRY_FUNC_RE = re.compile(r"^(predict|infer|inference|run_inference|segment|detect|run|main)(_\w+)?$")
WEIGHT_PATH_RE = re.compile(r"\.(pth|pt|ckpt|safetensors|onnx|h5|hdf5|pb|tflite)$", re.I)
EXAMPLE_DIR_RE = re.compile(r"(^|/)(examples?|demos?|samples?|sample_data|test_?data|testdata|data/(samples?|examples?))(/|$)", re.I)
EXAMPLE_NAME_RE = re.compile(r"(demo|example|sample)", re.I)
SIDE_DIR_RE = re.compile(r"(^|/)(comparisons?|baselines?|third_party|external|legacy|deprecated|experiments?)(/|$)", re.I)
DATA_EXT_RE = re.compile(r"\.(nii(\.gz)?|dcm|tiff?|png|jpe?g|npy|npz|csv|h5|pdb|cif|fasta|fa|wav|mha|mhd|nrrd|geojson|jp2)$", re.I)
FRAMEWORKS = [
    ("pytorch", re.compile(r"(^|[\s\"'=<>,\[])(torch|pytorch|lightning|monai|timm|nnunet)([\s\"'=<>~!,\]]|$)", re.I | re.M)),
    ("tensorflow", re.compile(r"(^|[\s\"'=<>,\[])(tensorflow|keras|tf-nightly)([\s\"'=<>~!,\]]|$)", re.I | re.M)),
    ("jax", re.compile(r"(^|[\s\"'=<>,\[])(jax|flax)([\s\"'=<>~!,\]]|$)", re.I | re.M)),
]
MAX_ENTRY_FILES = 10


@dataclass
class ScannedParam:
    spec: ParamSpec
    evidence: Evidence
    path: str


@dataclass
class RepoScan:
    paths: list[str] = field(default_factory=list)
    env_files: list[str] = field(default_factory=list)
    framework: str | None = None
    framework_evidence: Evidence | None = None
    entry_points: list[tuple[EntryPoint, Evidence]] = field(default_factory=list)
    params: list[ScannedParam] = field(default_factory=list)
    weight_files: list[str] = field(default_factory=list)
    example_data: list[str] = field(default_factory=list)
    readme_path: str | None = None
    readme_text: str = ""


def find_readme(paths: list[str]) -> str | None:
    top = [p for p in paths if "/" not in p and README_RE.match(p)]
    return sorted(top, key=lambda p: (not p.lower().endswith(".md"), p))[0] if top else None


def files_to_fetch(paths: list[str]) -> list[str]:
    """Small text files worth reading: env specs, README, likely entry scripts (shallow first)."""
    wanted = [p for p in paths if ENV_FILE_RE.search(p) and p.count("/") <= 2]
    if readme := find_readme(paths):
        wanted.append(readme)
    scripts = [
        p for p in paths
        if p.endswith(".py") and p.count("/") <= 2 and ENTRY_NAME_RE.search(PurePosixPath(p).stem)
        and not re.search(r"(^|/)(tests?|docs?)/", p)
    ]
    scripts.sort(key=lambda p: (bool(SIDE_DIR_RE.search(p)), not re.search(r"infer|predict|demo", p, re.I), p.count("/"), p))
    return list(dict.fromkeys(wanted + scripts[:MAX_ENTRY_FILES]))


def _line(text: str, lineno: int) -> str:
    lines = text.splitlines()
    return lines[lineno - 1].strip() if 0 < lineno <= len(lines) else ""


def _literal(node: ast.AST | None):
    if node is None:
        return None
    try:
        return ast.literal_eval(node)
    except (ValueError, SyntaxError, TypeError, MemoryError, RecursionError):
        return None


_TYPE_MAP = {"int": "int", "float": "float", "str": "string", "bool": "bool"}


def _param_from_call(call: ast.Call, flag_arg_index: int = 0) -> ParamSpec | None:
    flags = [a.value for a in call.args if isinstance(a, ast.Constant) and isinstance(a.value, str)]
    if not flags:
        return None
    long_flags = [f for f in flags if f.startswith("--")]
    name = (long_flags[0] if long_flags else flags[0]).lstrip("-").replace("-", "_")
    if not name or not re.match(r"^\w+$", name):
        return None
    kw = {k.arg: k.value for k in call.keywords if k.arg}
    action = _literal(kw.get("action"))
    choices = _literal(kw.get("choices"))
    type_node = kw.get("type")
    ptype = "string"
    if action in ("store_true", "store_false") or kw.get("is_flag") is not None:
        ptype = "bool"
    elif isinstance(type_node, ast.Name) and type_node.id in _TYPE_MAP:
        ptype = _TYPE_MAP[type_node.id]
    elif isinstance(type_node, ast.Attribute) and type_node.attr.upper() in ("INT", "FLOAT", "STRING", "BOOL"):
        ptype = {"INT": "int", "FLOAT": "float", "STRING": "string", "BOOL": "bool"}[type_node.attr.upper()]
    default = _literal(kw.get("default"))
    if action == "store_true" and default is None:
        default = False
    if isinstance(choices, (list, tuple)) and choices and all(isinstance(c, (str, int, float)) for c in choices):
        ptype, choices = "enum", [str(c) for c in choices]
    else:
        choices = None
    help_text = _literal(kw.get("help"))
    try:
        return ParamSpec(
            name=name, type=ptype, default=default if isinstance(default, (str, int, float, bool)) else None,
            choices=choices, doc=help_text if isinstance(help_text, str) else None,
        )
    except ValueError:
        return None


def _calls_parse_args(stmt: ast.stmt) -> bool:
    if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return False
    return any(
        isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in ("parse_args", "parse_known_args")
        for n in ast.walk(stmt)
    )


def scan_python(path: str, text: str) -> tuple[list[tuple[EntryPoint, Evidence]], list[ScannedParam], set[str]]:
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return [], [], set()
    entries: list[tuple[EntryPoint, Evidence]] = []
    params: list[ScannedParam] = []
    imports: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.add(node.module.split(".")[0])
        elif isinstance(node, ast.If):
            t = node.test
            if (isinstance(t, ast.Compare) and isinstance(t.left, ast.Name) and t.left.id == "__name__"
                    and any(isinstance(c, ast.Constant) and c.value == "__main__" for c in t.comparators)):
                ev = Evidence(source="code", loc=f"{path}:{node.lineno}", quote=_line(text, node.lineno), verified=True)
                entries.append((EntryPoint(path=path, kind="cli", line=node.lineno), ev))
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("add_argument", "option"):
            spec = _param_from_call(node)
            if spec:
                ev = Evidence(source="code", loc=f"{path}:{node.lineno}", quote=_line(text, node.lineno), verified=True)
                params.append(ScannedParam(spec.model_copy(update={"evidence": f"{path}:{node.lineno}"}), ev, path))
    has_main_guard = any(e.kind == "cli" for e, _ in entries)
    for node in tree.body:
        # Script-style entry: argparse parsed at module level without a __main__ guard
        if not has_main_guard and _calls_parse_args(node):
            ev = Evidence(source="code", loc=f"{path}:{node.lineno}", quote=_line(text, node.lineno), verified=True)
            entries.append((EntryPoint(path=path, kind="cli", line=node.lineno), ev))
            has_main_guard = True
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and ENTRY_FUNC_RE.match(node.name):
            ev = Evidence(source="code", loc=f"{path}:{node.lineno}", quote=_line(text, node.lineno), verified=True)
            entries.append((EntryPoint(path=path, kind="function", symbol=node.name, line=node.lineno), ev))
    return entries, params, imports


def _console_scripts(path: str, text: str) -> list[tuple[EntryPoint, Evidence]]:
    out: list[tuple[EntryPoint, Evidence]] = []
    if path.endswith("pyproject.toml"):
        try:
            data = tomllib.loads(text)
        except tomllib.TOMLDecodeError:
            return out
        for name, target in (data.get("project", {}).get("scripts") or {}).items():
            line_no = next((i for i, l in enumerate(text.splitlines(), 1) if l.strip().startswith(name)), None)
            ev = Evidence(source="code", loc=f"{path}:{line_no or 1}", quote=_line(text, line_no or 1), verified=True)
            out.append((EntryPoint(path=path, kind="console_script", symbol=f"{name} = {target}", line=line_no), ev))
    elif path.endswith("setup.py"):
        for i, line in enumerate(text.splitlines(), 1):
            if m := re.search(r"['\"]([\w.-]+)\s*=\s*([\w.]+:[\w.]+)['\"]", line):
                ev = Evidence(source="code", loc=f"{path}:{i}", quote=line.strip(), verified=True)
                out.append((EntryPoint(path=path, kind="console_script", symbol=f"{m.group(1)} = {m.group(2)}", line=i), ev))
    elif PurePosixPath(path).name.lower().startswith("dockerfile"):
        for i, line in enumerate(text.splitlines(), 1):
            if re.match(r"\s*(CMD|ENTRYPOINT)\b", line, re.I):
                ev = Evidence(source="code", loc=f"{path}:{i}", quote=line.strip(), verified=True)
                out.append((EntryPoint(path=path, kind="docker", symbol=line.strip(), line=i), ev))
    return out


def entry_rank(ep: EntryPoint) -> tuple:
    """Lower is better: console scripts and inference-named files first, side folders (baselines, comparisons) last."""
    return (
        bool(SIDE_DIR_RE.search(ep.path)),
        ep.kind not in ("console_script", "docker") and not re.search(r"infer|predict|demo", ep.path + (ep.symbol or ""), re.I),
        ep.path.count("/"),
        ep.path,
        ep.line or 0,
    )


def scan(paths: list[str], texts: dict[str, str]) -> RepoScan:
    rs = RepoScan(paths=paths)
    rs.env_files = [p for p in paths if ENV_FILE_RE.search(p) and p.count("/") <= 2]
    rs.readme_path = find_readme(paths)
    rs.readme_text = texts.get(rs.readme_path or "", "")
    rs.weight_files = [p for p in paths if WEIGHT_PATH_RE.search(p)]
    rs.example_data = [
        p for p in paths
        if DATA_EXT_RE.search(p) and (EXAMPLE_DIR_RE.search(p) or EXAMPLE_NAME_RE.search(PurePosixPath(p).name))
    ][:50]
    rs.example_data += [p for p in paths if p.endswith(".ipynb") and re.search(r"demo|example|tutorial|quickstart", p, re.I)][:10]

    all_imports: set[str] = set()
    for path, text in texts.items():
        if path.endswith(".py") and not path.endswith("setup.py"):
            entries, params, imports = scan_python(path, text)
            rs.entry_points.extend(entries)
            rs.params.extend(params)
            all_imports |= imports
        rs.entry_points.extend(_console_scripts(path, text))

    rs.entry_points.sort(key=lambda e: entry_rank(e[0]))
    for fw, rx in FRAMEWORKS:
        for path in rs.env_files:
            text = texts.get(path, "")
            if m := rx.search(text):
                line_no = text[: m.start()].count("\n") + 1
                rs.framework = fw
                rs.framework_evidence = Evidence(source="code", loc=f"{path}:{line_no}", quote=_line(text, line_no), verified=True)
                break
        if rs.framework:
            break
    if not rs.framework:
        import_map = {"torch": "pytorch", "monai": "pytorch", "tensorflow": "tensorflow", "keras": "tensorflow", "jax": "jax", "flax": "jax"}
        found = [import_map[i] for i in sorted(all_imports) if i in import_map]
        rs.framework = found[0] if found else ("none" if texts else None)
    return rs
