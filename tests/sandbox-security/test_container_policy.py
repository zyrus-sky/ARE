"""Container tier policy tests that need no Docker: run/build flags, proxy allowlist, pickle scanner,
dependency repair rules and environment detection (implementation_plan.md §7, CONTRIBUTING.md §5)."""

import io
import os
import pickle
import zipfile
from pathlib import Path

import pytest

from services.sandbox.container import policy
from services.sandbox.container.builder import (KNOWN_PATCHES, _PATCH_SCRIPT, EnvSpec, detect_env, known_patches_for,
                                                missing_python_modules, missing_system_libraries, propose_repair)
from services.sandbox.container.tools import picklescan, proxy


# ─── Run / build flags ────────────────────────────────────────────────────────

def _run_args(**kw):
    spec = policy.RunSpec(image="are-block/x:1", command=["python", "run.py"], name="are-run-1",
                          mounts=[policy.Mount(Path("/data/in"), "/in"), policy.Mount(Path("/data/out"), "/out", read_only=False)], **kw)
    return policy.run_args(spec)


def _flag(args, name):
    return args[args.index(name) + 1]


def test_run_gets_a_bounded_noexec_shm():
    spec = policy.RunSpec(image="are-block/x:1", command=["python"], name="r")
    podman, docker = policy.run_args(spec, engine="podman"), policy.run_args(spec, engine="docker")
    shm = podman[podman.index("/dev/shm:rw,nosuid,nodev,noexec,size=256m") - 1]
    assert shm == "--tmpfs" and podman.index("/dev/shm:rw,nosuid,nodev,noexec,size=256m") < podman.index("are-block/x:1")
    assert docker[docker.index("--shm-size") + 1] == "256m" and not any(a.startswith("/dev/shm") for a in docker)


def test_podman_run_gets_no_implicit_writable_tmpfs():
    spec = policy.RunSpec(image="are-block/x:1", command=["true"], name="are-run-1")
    podman, docker = policy.run_args(spec, engine="podman"), policy.run_args(spec)
    assert "--read-only-tmpfs=false" in podman and "--read-only-tmpfs=false" not in docker
    assert podman.index("--read-only-tmpfs=false") < podman.index("are-block/x:1")  # a flag, not a command arg


def test_run_phase_is_locked_down():
    args = _run_args()
    assert _flag(args, "--network") == "none"
    assert "--read-only" in args
    assert _flag(args, "--cap-drop") == "ALL"
    assert _flag(args, "--security-opt") == "no-new-privileges"
    assert _flag(args, "--user") == policy.RUN_USER and not policy.RUN_USER.startswith("0")
    assert _flag(args, "--memory") == _flag(args, "--memory-swap")  # no swap escape
    assert "--pids-limit" in args and "--cpus" in args
    assert "--privileged" not in args and "--gpus" not in args
    assert not any(a.startswith(("--volume", "-v")) for a in args)
    assert f"type=bind,source={Path('/data/in')},target=/in,readonly" in args
    assert f"type=bind,source={Path('/data/out')},target=/out" in args


def test_run_phase_env_is_explicit_only(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-secret")
    args = _run_args()
    envs = [args[i + 1] for i, a in enumerate(args) if a == "--env"]
    assert {e.split("=", 1)[0] for e in envs} == set(policy.RUN_ENV)
    assert "--env-file" not in args and not any("sk-secret" in a for a in args)


def test_gpu_only_when_requested():
    assert _flag(_run_args(gpu=True), "--gpus") == "all"


def test_build_container_has_no_capabilities_and_only_proxy_egress():
    args = policy.build_container_args("are-build-1", "python:3.11-slim", "are-build-net", "http://are-proxy-1:3128",
                                       [policy.Mount(Path("/w/src"), "/src")])
    assert _flag(args, "--network") == "are-build-net"
    assert _flag(args, "--cap-drop") == "ALL" and "--cap-add" not in args
    assert "HTTPS_PROXY=http://are-proxy-1:3128" in args
    assert f"type=bind,source={Path('/w/src')},target=/src,readonly" in args


# ─── Allowlist ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("host,ok", [
    ("pypi.org", True), ("files.pythonhosted.org", True), ("cdn-lfs.hf.co", True),
    ("objects.githubusercontent.com", True), ("huggingface.co", True), ("download-r2.pytorch.org", True),
    ("evil.com", False), ("pypi.org.evil.com", False), ("notpypi.org", False),
    ("169.254.169.254", False), ("127.0.0.1", False), ("localhost", False), ("", False),
])
def test_host_allowlist(host, ok):
    assert policy.host_allowed(host, policy.BUILD_ALLOWLIST) is ok
    assert proxy.host_allowed(host, list(policy.BUILD_ALLOWLIST)) is ok  # proxy uses the same rule


def test_extra_hosts_from_readiness_links():
    hosts = policy.extra_hosts_for(["s3://dataforgood-fb-data/forests/", "https://dl.fbaipublicfiles.com/sam.pth", "hf://x/y"])
    assert hosts == ["dataforgood-fb-data.s3.amazonaws.com", "dl.fbaipublicfiles.com"]


def test_proxy_rejects_private_addresses(monkeypatch):
    monkeypatch.setattr(proxy.socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("10.0.0.5", 443))])
    assert proxy.public_address("pypi.org", 443) is None
    monkeypatch.setattr(proxy.socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("151.101.0.223", 443))])
    assert proxy.public_address("pypi.org", 443) == "151.101.0.223"


# ─── Pickle scanner ───────────────────────────────────────────────────────────

class _Evil:
    def __reduce__(self):
        return (os.system, ("echo pwned > PWNED.txt",))


def test_malicious_pickle_is_flagged_without_executing(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    data = pickle.dumps(_Evil(), protocol=4)
    report = picklescan.scan_bytes(data, "evil.pkl")
    assert report["verdict"] == "unsafe"
    assert any(d.endswith(".system") for d in report["dangerous"])
    assert not (tmp_path / "PWNED.txt").exists()


def test_old_protocol_global_opcode_is_flagged():
    data = b"cos\nsystem\n(S'id'\ntR."
    assert picklescan.scan_bytes(data, "p0.pkl")["verdict"] == "unsafe"


def test_torch_style_zip_checkpoint_is_safe():
    # Mimic torch.save's zip layout: archive/data.pkl referencing torch rebuild helpers
    pkl = pickle.dumps({"weight": 1}, protocol=2).replace(b"}", b"}", 1)
    body = (b"\x80\x02ctorch._utils\n_rebuild_tensor_v2\nq\x00" + b"ccollections\nOrderedDict\nq\x01)Rq\x02.")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("archive/data.pkl", body)
        zf.writestr("archive/data/0", b"\x00" * 16)
    report = picklescan.scan_bytes(buf.getvalue(), "model.pt")
    assert report["format"] == "zip" and report["verdict"] == "safe", report
    assert picklescan.scan_bytes(pkl, "plain.pkl")["verdict"] == "safe"


def test_unknown_globals_need_review_and_scan_path_skips_safetensors(tmp_path):
    (tmp_path / "a.pkl").write_bytes(b"\x80\x02cmylib.models\nNet\nq\x00.")
    (tmp_path / "b.safetensors").write_bytes(b"not a pickle")
    summary = picklescan.summarize(picklescan.scan_path(str(tmp_path)))
    assert summary["verdict"] == "review"
    assert [Path(f["path"]).name for f in summary["files"]] == ["a.pkl"]


# ─── Repair rules ─────────────────────────────────────────────────────────────

def test_repair_unpins_unavailable_version():
    log = "ERROR: Could not find a version that satisfies the requirement torch==1.7.1 (from versions: 2.0.0)"
    desc, reqs, base = propose_repair(log, ["torch==1.7.1", "numpy==1.21"], "python:3.11-slim", set())
    assert reqs == ["torch", "numpy==1.21"] and base == "python:3.11-slim" and "torch" in desc


def test_repair_switches_to_compilers_then_older_python_then_unpins_all():
    used: set[str] = set()
    _, _, base = propose_repair("error: command 'gcc' failed with exit status 1", ["x==1"], "python:3.11-slim", used)
    assert base == "python:3.11"
    _, _, base = propose_repair("ERROR: Package 'x' requires a different Python: 3.11.9 not in '<3.10'", ["x==1"], base, used)
    assert base == "python:3.10"
    _, reqs, _ = propose_repair("ERROR: ResolutionImpossible: conflicting dependencies", ["a==1", "b==2"], base, used)
    assert reqs == ["a", "b"]
    assert propose_repair("ERROR: ResolutionImpossible", ["a==1"], base, used) is None  # each rule once


def test_repair_retries_a_corrupted_download_once():
    log = "ERROR: THESE PACKAGES DO NOT MATCH THE HASHES FROM THE REQUIREMENTS FILE.\n    unknown package:"
    used: set[str] = set()
    assert propose_repair(log, ["a"], "python:3.11-slim", used) == ("retried after a failed or corrupted download", ["a"], "python:3.11-slim")
    assert propose_repair(log, ["a"], "python:3.11-slim", used) is None


def test_import_errors_name_libraries_and_installable_modules_only():
    failed = {"rasterio": "ImportError: libexpat.so.1: cannot open shared object file: No such file or directory",
              "cv2": "ImportError: libGL.so.1: cannot open shared object file",
              "segment_anything": "ModuleNotFoundError: No module named 'torchvision'",
              "pkg": "ModuleNotFoundError: No module named 'totally_unknown_name.sub'"}
    assert missing_system_libraries(failed) == ["libGL.so.1", "libexpat.so.1"]
    assert missing_python_modules(failed, allowed=set()) == ["torchvision"]           # known mapping only
    assert missing_python_modules(failed, allowed={"totally_unknown_name"}) == ["torchvision", "totally_unknown_name"]
    assert missing_system_libraries({}) == [] and missing_python_modules({}, set()) == []


def test_opencv_gui_library_errors_lead_to_the_headless_build():
    from services.sandbox.container.builder import opencv_gui_failure
    assert opencv_gui_failure({"cv2": "ImportError: libGL.so.1: cannot open shared object file"})
    # hls-foundation-os: mmseg imports mmcv, which imports cv2; the error names only the library
    assert opencv_gui_failure({"mmseg": "ImportError: libGL.so.1: cannot open shared object file: No such file or directory"})
    assert opencv_gui_failure({"pkg": "ImportError: libgthread-2.0.so.0: cannot open shared object file"})
    assert not opencv_gui_failure({"rasterio": "ImportError: libexpat.so.1: cannot open shared object file"})
    assert not opencv_gui_failure({"mmseg": "ModuleNotFoundError: No module named 'mmcv'"})
    assert not opencv_gui_failure({})


def test_known_patches_match_only_their_own_error():
    err = {"timm": "ImportError: cannot import name 'container_abcs' from 'torch._six' (/usr/local/lib/python3.8/site-packages/torch/_six.py)"}
    assert [p["id"] for p in known_patches_for(err)] == ["timm-0.3-torch-six"]
    assert known_patches_for({"timm": "No module named 'timm'"}) == []
    assert known_patches_for({"other": "cannot import name 'inf' from 'torch._six'"}) == []
    for p in KNOWN_PATCHES:             # every patch names one package, its versions, a file in it and why
        assert p["package"] and p["versions"] and not p["file"].startswith(("/", "..")) and p["why"] and p["replace"]


def test_known_patch_script_edits_only_the_matching_installed_version(tmp_path, monkeypatch):
    import json
    import subprocess
    import sys
    pkg = tmp_path / "site" / "fakepkg"
    (pkg / "models" / "layers").mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "models" / "__init__.py").write_text("")
    helpers = pkg / "models" / "layers" / "helpers.py"
    helpers.write_text("from torch._six import container_abcs\n")
    dist = tmp_path / "site" / "fakepkg-0.3.2.dist-info"
    dist.mkdir()
    (dist / "METADATA").write_text("Metadata-Version: 2.1\nName: fakepkg\nVersion: 0.3.2\n")
    spec = {"package": "fakepkg", "versions": ["0.3.2"], "file": "models/layers/helpers.py",
            "replace": [["from torch._six import container_abcs", "import collections.abc as container_abcs"]]}
    run = lambda s: json.loads(subprocess.run([sys.executable, "-c", _PATCH_SCRIPT, json.dumps(s)], capture_output=True, text=True,
                                              env={**os.environ, "PYTHONPATH": str(tmp_path / "site")}).stdout.strip().splitlines()[-1])
    assert run({**spec, "versions": ["0.4.0"]}) == {"applied": False, "why": "version 0.3.2"}
    assert run(spec)["applied"] and helpers.read_text() == "import collections.abc as container_abcs\n"
    assert run(spec) == {"applied": False, "why": "text not found"}          # already patched: nothing to do


def test_repairs_never_touch_repository_code():
    # The only outputs are a new requirements list and a base image name
    out = propose_repair("No matching distribution found for foo==9.9 ", ["foo==9.9"], "python:3.11-slim", set())
    assert isinstance(out[1], list) and out[2].startswith("python:")


# ─── Environment detection ────────────────────────────────────────────────────

def test_detect_env_prefers_requirements_and_drops_custom_indexes(tmp_path):
    (tmp_path / "requirements.txt").write_text("--index-url https://evil.example/simple\ntorch>=2 # cpu ok\n-r extra.txt\n-e .\n")
    (tmp_path / "extra.txt").write_text("numpy\n")
    (tmp_path / "requirements-dev.txt").write_text("pytest\n")
    (tmp_path / "setup.py").write_text("")
    (tmp_path / "Dockerfile").write_text("FROM x")
    env = detect_env(tmp_path)
    assert env.kind == "requirements" and env.requirements == ["torch>=2", "numpy"] and env.installable
    assert any("Dockerfile" in n for n in env.notes)


def test_detect_env_conda_and_none(tmp_path):
    (tmp_path / "environment.yml").write_text("dependencies:\n  - python=3.9\n  - pytorch=1.12\n  - cudatoolkit\n  - pip:\n    - timm==0.4.12\n")
    env = detect_env(tmp_path)
    assert env.kind == "environment.yml" and env.requirements == ["torch==1.12.*", "timm==0.4.12"] and env.python == "3.9"
    empty = tmp_path / "empty"
    empty.mkdir()
    assert detect_env(empty) == EnvSpec("none", [], False, ["no dependency specification found"])


def test_cpu_builds_pin_cpu_torch_when_pip_plans_cuda():
    import json

    from services.sandbox.container.builder import cpu_torch_pins
    report = json.dumps({"install": [
        {"metadata": {"name": "torch", "version": "2.14.1"}},          # PyPI CUDA build -> pin +cpu
        {"metadata": {"name": "torchvision", "version": "0.29.1+cpu"}},  # already CPU
        {"metadata": {"name": "monai", "version": "1.6.1"}},
    ]})
    assert cpu_torch_pins(report) == ["torch==2.14.1+cpu"]
    assert cpu_torch_pins("not json") == [] and cpu_torch_pins("[]") == []


def test_import_scan_separates_local_stdlib_and_third_party(tmp_path):
    from services.sandbox.container.deps import core_modules, scan_imports, to_requirements
    (tmp_path / "models").mkdir()
    (tmp_path / "models" / "net.py").write_text("import torch\nimport numpy as np\n")
    (tmp_path / "mypkg").mkdir()
    (tmp_path / "mypkg" / "__init__.py").write_text("from .core import x\n")
    (tmp_path / "inference.py").write_text("import os, json\nimport cv2\nfrom PIL import Image\nfrom models.net import Net\nimport mypkg\n")
    (tmp_path / "plot_once.py").write_text("import wandb\nimport torch\n")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "t.py").write_text("import pytest\nimport hypothesis\n")
    scan = scan_imports(tmp_path)
    assert set(scan.counts) == {"torch", "numpy", "cv2", "PIL", "wandb"}       # no stdlib, local or test-only imports
    assert scan.entry == {"cv2", "PIL"} and scan.packages == ["mypkg"]
    assert scan.package_imports == set()
    assert set(core_modules(scan)) == {"torch", "cv2", "PIL"}                  # wandb: one non-entry file only
    reqs, skipped = to_requirements({"cv2", "PIL", "sklearn", "osgeo", "some_pkg"})
    assert set(reqs) == {"opencv-python-headless", "pillow", "scikit-learn", "some-pkg"} and skipped == ["osgeo"]


def test_conda_env_files_are_found_by_name_or_content(tmp_path):
    from services.sandbox.container.builder import detect_env, find_conda_env
    (tmp_path / "docker-compose.yml").write_text("services:\n  web: {}\n")
    assert find_conda_env(tmp_path) is None
    (tmp_path / "satmae_env.yaml").write_text("name: x\nchannels:\n  - pytorch\ndependencies:\n  - numpy\n")
    assert find_conda_env(tmp_path).name == "satmae_env.yaml"
    (tmp_path / "env.yml").write_text("channels: [defaults]\ndependencies:\n  - python=3.8\n  - pip:\n    - timm==0.3.2\n")
    env = detect_env(tmp_path)
    assert env.kind == "environment.yml" and env.requirements == ["timm==0.3.2"]


def test_missing_git_switches_to_the_full_base_image():
    log = "ERROR: Error [Errno 2] No such file or directory: 'git' while executing command git version"
    used: set[str] = set()
    desc, _, base = propose_repair(log, [], "docker.io/library/python:3.11-slim", used)
    assert base == "docker.io/library/python:3.11" and "git" in desc
    assert propose_repair(log, [], base, used) is None


def test_exported_conda_env_keeps_imported_packages_python_and_pip_section(tmp_path):
    from services.sandbox.container.builder import detect_env
    lines = ["name: x", "channels:", "  - pytorch", "  - conda-forge", "dependencies:",
             "  - _libgcc_mutex=0.1=main", "  - cairo=1.16.0=h1", "  - hdf5=1.10.6=h2", "  - numpy=1.21.2=py37h3",
             "  - pytorch=1.11.0=py3.7_cpu_0", "  - jupyterlab=3.3.2=pyhd", "  - python=3.7.13=h12debd9_0",
             "  - pip:", "    - wandb==0.12.14"]
    (tmp_path / "env.yml").write_text("\n".join(lines) + "\n")
    (tmp_path / "train.py").write_text("import numpy\nimport torch\nimport wandb\n")
    env = detect_env(tmp_path)
    assert env.requirements == ["numpy==1.21.2", "torch==1.11.0", "wandb==0.12.14"]  # no C libs, channels or jupyter
    assert "jupyterlab==3.3.2" in env.constraints and not any(c.startswith(("_", "wandb")) for c in env.constraints)
    assert env.python == "3.7"


def test_unpinned_package_missing_from_pypi_is_dropped():
    log = "ERROR: Could not find a version that satisfies the requirement cairo (from versions: none)\nERROR: No matching distribution found for cairo\n"
    desc, reqs, _ = propose_repair(log, ["numpy", "cairo"], "python:3.11-slim", set())
    assert reqs == ["numpy"] and "cairo" in desc


def test_comparison_folders_do_not_drive_dependency_inference(tmp_path):
    from services.sandbox.container.deps import core_modules, scan_imports
    (tmp_path / "medsam_infer.py").write_text("import torch\nimport numpy\n")
    (tmp_path / "comparisons" / "nnunet").mkdir(parents=True)
    for i in range(5):
        (tmp_path / "comparisons" / "nnunet" / f"infer_{i}.py").write_text("import nnunetv2\nimport transformers\n")
    (tmp_path / "deep" / "er" / "tools").mkdir(parents=True)
    (tmp_path / "deep" / "er" / "tools" / "run_app.py").write_text("import modal\n")
    scan = scan_imports(tmp_path)
    assert {"nnunetv2", "transformers", "modal"} <= set(scan.counts)       # still visible for repos that declare nothing
    assert set(core_modules(scan)) == {"torch", "numpy"}


def test_package_module_level_imports_reach_the_smoke_set(tmp_path):
    from services.sandbox.container.deps import core_modules, scan_imports
    pkg = tmp_path / "segment_anything"
    (pkg / "utils").mkdir(parents=True)
    (pkg / "__init__.py").write_text("from .build import build\n")
    (pkg / "build.py").write_text("import torch\n\ndef build():\n    import pycocotools\n")   # function-level: optional
    (pkg / "utils" / "transforms.py").write_text("from torchvision.transforms.functional import resize\n")
    for i in range(30):   # a big repo, so two files are below the "used across the codebase" threshold
        (tmp_path / f"script_{i}.py").write_text("import numpy\n")
    scan = scan_imports(tmp_path)
    assert scan.package_imports == {"torch", "torchvision"}
    assert {"torch", "torchvision"} <= set(core_modules(scan)) and "pycocotools" not in core_modules(scan)


# ─── OpenMMLab wheels (proposal 2026-10-08, hls-foundation-os) ────────────────

def test_openmmlab_rebuild_only_for_mmcv_and_only_through_an_allowlisted_index():
    from urllib.parse import urlparse
    from services.sandbox.container.builder import OPENMMLAB_CPU, needs_openmmlab
    assert needs_openmmlab({"mmcv": "ModuleNotFoundError: No module named 'mmcv._ext'"}, "")
    assert needs_openmmlab({"mmcv.ops": "ImportError"}, "")
    assert needs_openmmlab({}, "ERROR: Failed building wheel for mmcv-full")
    # the hls-foundation-os build: mmcv itself is not smoke-imported, the modules that need it fail
    assert needs_openmmlab({"mmseg": "ModuleNotFoundError: No module named 'mmcv'"}, "imported but could not be installed: mmcv")
    assert not needs_openmmlab({"mmseg": "No module named 'mmcvx'"}, "")
    assert not needs_openmmlab({"timm": "ImportError"}, "Successfully installed mmcv-full-1.7.1")
    assert policy.host_allowed(urlparse(OPENMMLAB_CPU.find_links).hostname, policy.BUILD_ALLOWLIST)
    assert not policy.host_allowed("evil-openmmlab.com", policy.BUILD_ALLOWLIST)


def test_an_extra_wheel_index_gets_a_longer_pip_timeout():
    from types import SimpleNamespace

    from services.sandbox.container.builder import FIND_LINKS_TIMEOUT_S, OPENMMLAB_CPU, ContainerBuilder

    class Docker:
        def __init__(self):
            self.envs = []

        def __call__(self, args, timeout=None, input_text=None):
            return SimpleNamespace(ok=True, out="", err="")

        def exec(self, container, cmd, timeout=None, env=None, **kw):
            self.envs.append(env)
            return SimpleNamespace(ok=True, out="", err="", timed_out=False)
    docker = Docker()
    b = ContainerBuilder(docker=docker, fetch_bytes=lambda url: b"")
    env = EnvSpec(kind="package", installable=True)
    assert b._install("c", env, [], gpu=False, find_links=OPENMMLAB_CPU.find_links)[0]
    assert docker.envs[-1]["PIP_FIND_LINKS"] == OPENMMLAB_CPU.find_links
    assert docker.envs[-1]["PIP_DEFAULT_TIMEOUT"] == str(FIND_LINKS_TIMEOUT_S)
    docker.envs.clear()
    assert b._install("c", env, [], gpu=False)[0]
    assert all("PIP_DEFAULT_TIMEOUT" not in (e or {}) for e in docker.envs)       # only for the extra index


def test_imports_inferred_under_the_openmmlab_override_get_its_wheels_pins_and_mmcv_full():
    from services.sandbox.container.builder import OPENMMLAB_CPU, ContainerBuilder

    calls = []
    b = ContainerBuilder(docker=None, fetch_bytes=lambda url: b"")
    b._install = lambda container, env, reqs, gpu, find_links=None: (calls.append((reqs, env.constraints, find_links)), (True, ""))[1]
    assert b._install_inferred("c", ["mmcv", "einops"], gpu=False, override=OPENMMLAB_CPU) == (["mmcv", "einops"], [])
    reqs, pins, links = calls[-1]
    assert reqs == ["mmcv-full>=1.3.13,<1.8.0", "einops"]       # PyPI's mmcv is 2.x: no mmcv.runner, rejected by mmseg 0.x
    assert pins == OPENMMLAB_CPU.constraints and links == OPENMMLAB_CPU.find_links
    b._install_inferred("c", ["mmcv"], gpu=False)
    assert calls[-1] == (["mmcv"], [], None)                      # without the override nothing changes


def test_override_replaces_only_its_own_pins():
    from services.sandbox.container.builder import OPENMMLAB_CPU, apply_override
    env = EnvSpec(kind="package", requirements=["mmsegmentation"], installable=True, python="3.11",
                  constraints=["torch==2.1.0", "numpy==1.24.4"])
    out = apply_override(env, OPENMMLAB_CPU)
    assert out.python == "3.9" and out.requirements == ["mmsegmentation"] and out.installable
    assert out.constraints == ["numpy==1.24.4", "torch==1.13.1", "torchvision==0.14.1"]
    assert env.constraints == ["torch==2.1.0", "numpy==1.24.4"]                 # the detected environment is unchanged
