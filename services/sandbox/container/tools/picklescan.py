"""Static pickle scanner (stdlib only). Never unpickles: it walks opcodes with ``pickletools.genops``.

Runs inside the build container over downloaded weights (the host never touches weight bytes),
and is importable on the host for tests. Reports every global a pickle would import and classifies
it as dangerous (code execution, I/O, network), known-safe (tensor/array rebuilding), or unknown.

Usage: python picklescan.py PATH [PATH ...]   ->  JSON report on stdout
"""

from __future__ import annotations

import io
import json
import os
import pickletools
import sys
import zipfile

PICKLE_EXTS = (".pt", ".pth", ".ckpt", ".pkl", ".pickle", ".bin", ".joblib", ".model", ".tar")
NOT_PICKLE_EXTS = (".safetensors", ".onnx", ".h5", ".hdf5", ".pb", ".tflite", ".gguf", ".npz", ".json", ".txt")

DANGEROUS_MODULES = {
    "os", "posix", "nt", "subprocess", "sys", "socket", "shutil", "runpy", "webbrowser", "importlib",
    "pty", "ctypes", "code", "commands", "marshal", "pickle", "_pickle", "dill", "requests", "urllib",
    "urllib2", "httplib", "http", "ftplib", "telnetlib", "smtplib", "multiprocessing", "asyncio",
    "threading", "signal", "tempfile", "platform", "bdb", "pdb", "timeit", "trace", "glob",
    "zipimport", "ntpath", "posixpath", "operator", "shelve",
}
# functools, types, inspect and pathlib show up in legitimate checkpoints (e.g. saved hyperparameters);
# they are reported as "unknown" (review) rather than blocking.
DANGEROUS_BUILTINS = {
    "eval", "exec", "compile", "open", "__import__", "getattr", "setattr", "delattr", "globals",
    "locals", "input", "breakpoint", "vars", "memoryview", "apply", "execfile", "file", "reload",
}
SAFE_PREFIXES = (
    "torch.", "numpy.", "collections.OrderedDict", "collections.defaultdict", "collections.deque",
    "_codecs.encode", "copyreg._reconstructor", "argparse.Namespace", "__main__.",
)
SAFE_BUILTINS = {
    "set", "frozenset", "dict", "list", "tuple", "slice", "bytearray", "complex", "float", "int",
    "range", "bytes", "str", "bool", "object",
}
_STRING_OPS = {"SHORT_BINUNICODE", "BINUNICODE", "UNICODE", "BINUNICODE8", "SHORT_BINSTRING", "BINSTRING", "STRING"}


def classify(module: str, name: str) -> str:
    root = module.split(".")[0]
    if root in ("builtins", "__builtin__"):
        if name in DANGEROUS_BUILTINS:
            return "dangerous"
        return "safe" if name in SAFE_BUILTINS else "unknown"
    if root in DANGEROUS_MODULES:
        return "dangerous"
    full = f"{module}.{name}"
    return "safe" if full.startswith(SAFE_PREFIXES) or module.startswith(SAFE_PREFIXES) else "unknown"


def globals_in(data: bytes) -> list[tuple[str, str]]:
    """All (module, name) globals referenced by the pickle stream(s) in ``data``."""
    found: list[tuple[str, str]] = []
    stream = io.BytesIO(data)
    scanned = 0
    while stream.tell() < len(data):
        start = stream.tell()
        recent: list[str] = []
        memo: dict[int, object] = {}
        last = None
        try:
            for op, arg, _pos in pickletools.genops(stream):
                if op.name in _STRING_OPS:
                    last = arg if isinstance(arg, str) else arg.decode("latin-1", "replace")
                    recent.append(last)
                elif op.name == "MEMOIZE":
                    memo[len(memo)] = last
                elif op.name in ("PUT", "BINPUT", "LONG_BINPUT"):
                    memo[int(arg)] = last
                elif op.name in ("GET", "BINGET", "LONG_BINGET"):
                    last = memo.get(int(arg))
                    if isinstance(last, str):
                        recent.append(last)
                elif op.name in ("GLOBAL", "INST"):
                    module, _, name = str(arg).partition(" ")
                    found.append((module, name))
                elif op.name == "STACK_GLOBAL":
                    if len(recent) >= 2:
                        found.append((recent[-2], recent[-1]))
                    else:
                        found.append(("<unknown>", "<unknown>"))
                if op.name not in _STRING_OPS and op.name not in ("MEMOIZE", "BINPUT", "LONG_BINPUT", "PUT", "GET", "BINGET", "LONG_BINGET"):
                    last = None
            scanned += 1
        except Exception:
            # Legacy torch files append raw tensor bytes after their pickles: stop at the first non-pickle data
            if scanned == 0:
                stream.seek(start)
                raise ValueError("not a pickle stream")
            break
        if stream.tell() == start:
            break
    return found


def scan_bytes(data: bytes, label: str) -> dict:
    fmt = "pickle"
    try:
        streams: list[tuple[str, bytes]] = []
        if zipfile.is_zipfile(io.BytesIO(data)):
            fmt = "zip"
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                streams = [(n, zf.read(n)) for n in zf.namelist() if n.endswith(".pkl")]
        else:
            streams = [(label, data)]
        globs: list[tuple[str, str]] = []
        for _name, blob in streams:
            globs.extend(globals_in(blob))
    except ValueError:
        return {"path": label, "format": "not-pickle", "verdict": "skipped", "dangerous": [], "unknown": []}
    dangerous = sorted({f"{m}.{n}" for m, n in globs if classify(m, n) == "dangerous"})
    unknown = sorted({f"{m}.{n}" for m, n in globs if classify(m, n) == "unknown"})
    verdict = "unsafe" if dangerous else ("review" if unknown else "safe")
    return {"path": label, "format": fmt, "verdict": verdict, "dangerous": dangerous, "unknown": unknown[:50]}


def scan_path(path: str, max_bytes: int = 8 * 1024**3) -> list[dict]:
    results = []
    files = [path] if os.path.isfile(path) else [
        os.path.join(root, f) for root, _dirs, fs in os.walk(path) for f in fs
    ]
    for f in files:
        low = f.lower()
        if low.endswith(NOT_PICKLE_EXTS) or not low.endswith(PICKLE_EXTS):
            continue
        if os.path.getsize(f) > max_bytes:
            results.append({"path": f, "format": "too-large", "verdict": "review", "dangerous": [], "unknown": []})
            continue
        with open(f, "rb") as fh:
            results.append(scan_bytes(fh.read(), f))
    return results


def summarize(results: list[dict]) -> dict:
    order = {"unsafe": 3, "review": 2, "safe": 1, "skipped": 0}
    worst = max((r["verdict"] for r in results), key=lambda v: order[v], default="safe")
    return {"verdict": worst, "files": results}


if __name__ == "__main__":
    out = []
    for p in sys.argv[1:]:
        if os.path.exists(p):
            out.extend(scan_path(p))
    print(json.dumps(summarize(out)))
