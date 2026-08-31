"""What a repository imports (host side, ``ast`` only: nothing is imported or run), for two uses:

* repos that declare no or incomplete dependencies: install the third-party modules they import;
* the post-build smoke test: the modules the repo's core code needs must import in the run sandbox.
"""

from __future__ import annotations

import ast
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

MAX_FILES = 3000
MAX_FILE_BYTES = 1_000_000
MAX_SMOKE_MODULES = 15
SKIP_DIRS = {"tests", "test", "testing", "docs", "doc", ".github", "benchmarks", "benchmark", ".git", "build", "dist"}
ENTRY_RE = re.compile(r"(infer|predict|demo|main|app|cli|run|segment|detect|predictor)", re.I)
# Code that is not the method itself: comparisons with other methods, experiments, vendored copies
NON_CORE_DIRS = {"comparisons", "comparison", "baselines", "baseline", "experiments", "experiment", "legacy", "archive",
                 "third_party", "thirdparty", "external", "extern", "vendor", "scripts_old", "deprecated", "notebooks"}
MAX_ENTRY_DEPTH = 2   # entry-like files count only near the top of the repository
STDLIB = set(sys.stdlib_module_names) | {"__future__", "__main__"}

# Import name → PyPI distribution where they differ. None: not pip-installable here (system libraries or CUDA-only).
IMPORT_TO_PYPI: dict[str, str | None] = {
    "cv2": "opencv-python-headless", "PIL": "pillow", "skimage": "scikit-image", "sklearn": "scikit-learn",
    "yaml": "pyyaml", "bs4": "beautifulsoup4", "Bio": "biopython", "attr": "attrs", "dateutil": "python-dateutil",
    "dotenv": "python-dotenv", "jwt": "pyjwt", "magic": "python-magic", "serial": "pyserial", "usb": "pyusb",
    "zmq": "pyzmq", "Crypto": "pycryptodome", "OpenSSL": "pyopenssl", "google.protobuf": "protobuf",
    "pytorch_lightning": "pytorch-lightning", "lightning": "lightning", "hydra": "hydra-core", "omegaconf": "omegaconf",
    "fvcore": "fvcore", "iopath": "iopath", "einops": "einops", "timm": "timm", "monai": "monai",
    "SimpleITK": "SimpleITK", "nibabel": "nibabel", "pydicom": "pydicom", "rasterio": "rasterio", "fiona": "fiona",
    "shapely": "shapely", "pyproj": "pyproj", "geopandas": "geopandas", "xarray": "xarray", "netCDF4": "netCDF4",
    "h5py": "h5py", "tifffile": "tifffile", "imageio": "imageio", "tensorboardX": "tensorboardX",
    "tensorboard": "tensorboard", "wandb": "wandb", "mmcv": "mmcv", "mmseg": "mmsegmentation", "mmdet": "mmdet",
    "mmengine": "mmengine", "detectron2": None, "apex": None, "osgeo": None, "gdal": None, "cupy": None,
    "pycocotools": "pycocotools", "lpips": "lpips", "kornia": "kornia", "albumentations": "albumentations",
    "torchmetrics": "torchmetrics", "transformers": "transformers", "huggingface_hub": "huggingface_hub",
    "safetensors": "safetensors", "accelerate": "accelerate", "diffusers": "diffusers", "sentencepiece": "sentencepiece",
    "tokenizers": "tokenizers", "jax": "jax", "flax": "flax", "tensorflow": "tensorflow-cpu", "tf": None,
    "keras": "keras", "onnxruntime": "onnxruntime", "open3d": "open3d", "trimesh": "trimesh", "pyvista": "pyvista",
    "rdkit": "rdkit", "openmm": None, "torch_geometric": "torch-geometric", "dgl": "dgl", "networkx": "networkx",
    "matplotlib": "matplotlib", "seaborn": "seaborn", "pandas": "pandas", "numpy": "numpy", "scipy": "scipy",
    "torch": "torch", "torchvision": "torchvision", "torchaudio": "torchaudio", "tqdm": "tqdm", "requests": "requests",
    "deepforest": "deepforest", "segment_anything": "segment-anything", "IPython": "ipython", "ipywidgets": "ipywidgets",
    "jupyter": None, "google": None, "setuptools": None, "pkg_resources": None, "distutils": None,
    "qgis": None, "arcpy": None,   # desktop GIS applications, not installable from PyPI (optional plugins in GIS repos)
}
# Development-only tools that should never be installed into a block just because a script imports them
DEV_ONLY = {"pytest", "flake8", "black", "isort", "mypy", "pylint", "sphinx", "setuptools", "pip", "wheel"}


@dataclass
class ImportScan:
    counts: Counter = field(default_factory=Counter)   # third-party top-level module -> files importing it
    core_counts: Counter = field(default_factory=Counter)  # same, outside comparison/experiment folders
    entry: set[str] = field(default_factory=set)       # third-party modules imported by entry-like files
    local: set[str] = field(default_factory=set)       # top-level names the repository provides itself
    packages: list[str] = field(default_factory=list)  # root-level packages (directories with __init__.py)
    package_imports: set[str] = field(default_factory=set)  # third-party modules the packages import at module level
    files: int = 0


def _py_files(src: Path) -> list[Path]:
    out = []
    for p in src.rglob("*.py"):
        rel = p.relative_to(src).parts
        if any(part in SKIP_DIRS or part.startswith(".") for part in rel[:-1]):
            continue
        if p.name in ("setup.py", "conftest.py") or p.name.startswith("test_"):
            continue
        out.append(p)
        if len(out) >= MAX_FILES:
            break
    return out


def _module_level_imports(tree: ast.Module) -> set[str]:
    """Imports that run when the module is imported: not those inside functions or classes."""
    mods: set[str] = set()
    stack = list(tree.body)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        if isinstance(node, ast.Import):
            mods.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            mods.add(node.module.split(".")[0])
        else:
            stack.extend(ast.iter_child_nodes(node))
    return mods


def scan_imports(src: Path) -> ImportScan:
    scan = ImportScan()
    files = _py_files(src)
    # Anything the repo itself defines (module files, package/namespace dirs at any depth) is local: scripts
    # often put sibling directories on sys.path and import them by bare name.
    for p in src.rglob("*.py"):
        scan.local.add(p.stem)
        scan.local.update(part for part in p.relative_to(src).parts[:-1])
    scan.packages = sorted(d.name for d in src.iterdir() if d.is_dir() and (d / "__init__.py").is_file()
                           and d.name not in SKIP_DIRS and d.name.isidentifier())
    for p in files:
        try:
            if p.stat().st_size > MAX_FILE_BYTES:
                continue
            tree = ast.parse(p.read_text(encoding="utf-8", errors="replace"))
        except (SyntaxError, ValueError, OSError):
            continue
        scan.files += 1
        mods: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                mods.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                mods.add(node.module.split(".")[0])
        third = {m for m in mods if m and m not in STDLIB and m not in scan.local and m not in DEV_ONLY}
        rel = p.relative_to(src).parts
        non_core = any(part.lower() in NON_CORE_DIRS for part in rel[:-1])
        scan.counts.update(third)
        if rel[0] in scan.packages:   # importing the package (as the smoke test does) may run this file
            scan.package_imports.update(m for m in _module_level_imports(tree) if m in third)
        if not non_core:
            scan.core_counts.update(third)
            if ENTRY_RE.search(p.stem) and len(rel) <= MAX_ENTRY_DEPTH:
                scan.entry.update(third)
    return scan


def to_requirements(modules: list[str] | set[str]) -> tuple[list[str], list[str]]:
    """(pip requirement names, modules that cannot be pip-installed here)."""
    reqs, skipped = [], []
    for m in sorted(modules):
        name = IMPORT_TO_PYPI.get(m, m.replace("_", "-"))
        (reqs if name else skipped).append(name or m)
    return list(dict.fromkeys(reqs)), skipped


def core_modules(scan: ImportScan) -> list[str]:
    """Modules the smoke test must be able to import: everything entry-like files import, plus modules used across
    the codebase (≥2 files and ≥10% of files), plus what the repository's own packages import at module level (the
    smoke test imports those packages). Rarely used optional imports (a logger in one script) are left out."""
    threshold = max(2, scan.files // 10)
    common = {m for m, n in scan.core_counts.items() if n >= threshold}
    core = (scan.entry | common | scan.package_imports) - {m for m, v in IMPORT_TO_PYPI.items() if v is None}
    ranked = sorted(core, key=lambda m: (-scan.counts[m], m))
    return ranked[:MAX_SMOKE_MODULES]
