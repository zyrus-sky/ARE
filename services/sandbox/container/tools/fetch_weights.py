"""Download model weights inside the build container (stdlib only; goes through the allowlisting proxy
via HTTPS_PROXY, which urllib honours). Records size and sha256 for every file.

Supports hf://org/model (weight files listed by the Hugging Face API), https direct files,
zenodo.org record pages (files via the Zenodo API) and s3://bucket/prefix (public buckets).
Gated models are skipped: no tokens are ever passed into a sandbox.

Usage: python fetch_weights.py --out DIR [--max-bytes N] URI [URI ...]  -> JSON report on stdout
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

WEIGHT_RE = re.compile(r"\.(pth|pt|ckpt|safetensors|onnx|h5|hdf5|pb|tflite|bin|npz|pkl|joblib|model|tar)$", re.I)
SIDE_FILES_RE = re.compile(r"(^|/)(config\.json|[^/]*\.ya?ml|preprocessor_config\.json|tokenizer[^/]*\.json)$", re.I)
UA = {"User-Agent": "ARE-block-builder/0.1"}


def get(url: str, timeout: int = 60):
    return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout)


def get_json(url: str):
    with get(url) as r:
        return json.loads(r.read().decode("utf-8"))


def download(url: str, dest: str, budget: list[int]) -> dict:
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    h, size = hashlib.sha256(), 0
    with get(url, timeout=300) as r, open(dest, "wb") as out:
        while chunk := r.read(1 << 20):
            size += len(chunk)
            if size > budget[0]:
                out.close()
                os.remove(dest)
                raise ValueError("download budget exceeded")
            h.update(chunk)
            out.write(chunk)
    budget[0] -= size
    return {"path": dest, "url": url, "size": size, "sha256": h.hexdigest()}


def hf_files(model_id: str) -> list[tuple[str, str]]:
    info = get_json(f"https://huggingface.co/api/models/{model_id}")
    if info.get("gated"):
        raise PermissionError("gated model: accept its licence on Hugging Face; ARE does not pass tokens into sandboxes")
    names = [s["rfilename"] for s in info.get("siblings", [])]
    # Prefer safetensors when both formats exist (no pickle at all)
    has_st = any(n.endswith(".safetensors") for n in names)
    picked = [n for n in names if WEIGHT_RE.search(n) and not (has_st and n.endswith((".bin", ".pt", ".pth", ".ckpt")))]
    picked += [n for n in names if SIDE_FILES_RE.search(n)]
    return [(f"https://huggingface.co/{model_id}/resolve/main/{urllib.parse.quote(n)}", n) for n in dict.fromkeys(picked)]


def zenodo_files(url: str) -> list[tuple[str, str]]:
    rec = re.search(r"zenodo\.org/(?:records?|doi/10\.5281/zenodo\.)/?(\d+)", url)
    if not rec:
        return []
    data = get_json(f"https://zenodo.org/api/records/{rec.group(1)}")
    return [(f["links"]["self"], f["key"]) for f in data.get("files", []) if WEIGHT_RE.search(f["key"])]


def s3_files(uri: str) -> list[tuple[str, str]]:
    bucket, _, prefix = uri[len("s3://"):].partition("/")
    base = f"https://{bucket}.s3.amazonaws.com"
    with get(f"{base}/?list-type=2&prefix={urllib.parse.quote(prefix)}") as r:
        root = ET.fromstring(r.read())
    ns = {"s3": root.tag.split("}")[0].strip("{")} if root.tag.startswith("{") else {}
    keys = [k.text for k in root.iterfind(".//s3:Key" if ns else ".//Key", ns)]
    return [(f"{base}/{urllib.parse.quote(k)}", k) for k in keys if k and WEIGHT_RE.search(k)]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--max-bytes", type=int, default=6 * 1024**3)
    ap.add_argument("uris", nargs="*")
    args = ap.parse_args()
    budget = [args.max_bytes]
    report = {"files": [], "skipped": []}
    for uri in args.uris:
        try:
            if uri.startswith("hf://"):
                files = hf_files(uri[len("hf://"):])
            elif uri.startswith("s3://"):
                files = s3_files(uri)
            elif "zenodo.org/" in uri:
                files = zenodo_files(uri)
            elif uri.startswith("https://") and WEIGHT_RE.search(urllib.parse.urlparse(uri).path):
                files = [(uri, os.path.basename(urllib.parse.urlparse(uri).path))]
            else:
                report["skipped"].append({"uri": uri, "reason": "not a direct weight file"})
                continue
            if not files:
                report["skipped"].append({"uri": uri, "reason": "no weight files found"})
            safe_dir = re.sub(r"[^A-Za-z0-9._-]+", "_", uri)[:80]
            for url, name in files:
                rel = os.path.normpath(name).lstrip("/\\").replace("..", "_")
                report["files"].append(download(url, os.path.join(args.out, safe_dir, rel), budget))
        except Exception as e:  # report and continue with the next source
            report["skipped"].append({"uri": uri, "reason": f"{type(e).__name__}: {str(e)[:200]}"})
    print(json.dumps(report))


if __name__ == "__main__":
    sys.exit(main())
