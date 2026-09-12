"""R runtimes in the container builder (packs, §13): CRAN packages through the allowlisting proxy, a load check with
the network detached, the pickle scan, the commit and the smoke test in the run sandbox.

The engine is a scripted fake (no images are pulled). Until docs/proposals/2026-10-04-builder-r-runtimes.diff is
applied, the builder under test is that proposal applied to a temporary copy of builder.py and policy.py, so these
tests check exactly the code waiting for approval; afterwards they use the real modules.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import types
from pathlib import Path

import pytest

from services.sandbox.container import builder as real_builder, policy as real_policy
from services.sandbox.container.runner import RunResult
from services.sandbox.container.runtime import Result

ROOT = Path(__file__).resolve().parents[2]
PROPOSAL = ROOT / "docs" / "proposals" / "2026-10-04-builder-r-runtimes.diff"
FAKE_COMMIT = "c" * 40


def _module(path: Path, name: str, file_for: Path) -> types.ModuleType:
    mod = types.ModuleType(name)
    mod.__file__ = str(file_for)          # TOOLS_DIR and the project root resolve next to the real module
    sys.modules[name] = mod               # dataclasses look their module up while the class is created
    exec(compile(path.read_text(encoding="utf-8"), str(file_for), "exec"), mod.__dict__)
    return mod


@pytest.fixture(scope="module")
def mods():
    if hasattr(real_builder, "r_status"):
        return real_builder, real_policy
    tmp = Path(tempfile.mkdtemp())
    dst = tmp / "services" / "sandbox" / "container"
    dst.mkdir(parents=True)
    src = Path(real_builder.__file__).parent
    for f in ("builder.py", "policy.py"):
        shutil.copyfile(src / f, dst / f)
    subprocess.run(["git", "apply", "-p1", str(PROPOSAL)], cwd=tmp, check=True, capture_output=True)
    pol = _module(dst / "policy.py", "proposed_policy", src / "policy.py")
    b = _module(dst / "builder.py", "proposed_builder", src / "builder.py")
    b.policy = pol
    shutil.rmtree(tmp, ignore_errors=True)
    return b, pol


class FakeDocker:
    """Records every engine call; R scripts answer with the scripted lines."""
    engine = "docker"

    def __init__(self, b, install: str, check: str = "", lock: str = "survival==3.8-3\n"):
        self.b, self.install, self.check, self.lock = b, install, check, lock
        self.calls: list[tuple] = []

    def __call__(self, args, timeout=60, input_text=None):
        self.calls.append(("docker", list(args)))
        return Result(0, "", "")

    def available(self, retries=1, delay_s=10):
        return True

    def ensure_image(self, image, timeout=900):
        self.calls.append(("pull", image))
        return Result(0, "", "")

    def ensure_internal_network(self, name):
        return Result(0, "", "")

    def ensure_egress_network(self, name):
        return Result(0, "", "")

    def remove(self, name, retries=3, delay_s=10):
        self.calls.append(("remove", name))

    def exec(self, container, cmd, timeout=600, user=None, workdir=None, env=None):
        self.calls.append(("exec", list(cmd)))
        if cmd[:2] == ["Rscript", self.b.R_INSTALL_PATH]:
            return Result(0, self.install, "")
        if cmd[:2] == ["Rscript", self.b.R_CHECK_PATH]:
            return Result(0, self.check or "".join(f"ARE-R OK {p}\n" for p in cmd[2:]), "")
        if cmd[:2] == ["Rscript", self.b.R_LOCK_PATH]:
            return Result(0, self.lock, "")
        return Result(0, "", "")


def build(mods, tmp_path, monkeypatch, *, install="ARE-R OK survival 3.8-3\nARE-R OK metafor 4.8-0\n", check="",
          scan='{"verdict": "safe", "files": 0}', smoke=None, packages=("survival", "metafor (>= 4.6)"), snapshot="2026-10-01"):
    b, _ = mods
    docker = FakeDocker(b, install, check)
    runs: list[list[str]] = []

    def run_in_block(image, command, inputs_dir, outputs_dir, **kw):
        runs.append([image, *command])
        if image == b.PROXY_IMAGE:          # the scan image has none of the block's folders
            assert kw.get("workdir") == "/in", kw
        if command[:2] == ["python", "-c"]:
            return RunResult("ok", 0, scan + "\n", "", 0.1)
        return RunResult("ok", 0, smoke if smoke is not None else "".join(f"ARE-R OK {p}\n" for p in command[2:]), "", 0.1)
    monkeypatch.setattr(b, "run_in_block", run_in_block)
    src = tmp_path / "src"
    src.mkdir(exist_ok=True)
    (src / "main.R").write_text("library(survival)\n")
    builder = b.ContainerBuilder(docker=docker, work_root=tmp_path / "work", fetch_bytes=lambda url: b"")
    builder.fetch_source = lambda req, workdir: src
    res = builder.build(b.BuildRequest(block_id="medical-r-stats", repo_url="https://github.com/are-packs/medical-r-stats",
                                       commit=FAKE_COMMIT, language="r", r_packages=list(packages), r_snapshot=snapshot))
    return res, docker, runs


def test_r_build_installs_checks_offline_scans_commits_and_smoke_tests(mods, tmp_path, monkeypatch):
    b, pol = mods
    res, docker, runs = build(mods, tmp_path, monkeypatch)
    assert res.status == "built" and res.image == f"are-block/medical-r-stats:{FAKE_COMMIT[:12]}", res.notes
    assert ("pull", b.R_BASE) in docker.calls
    proxy = next(a for k, a in docker.calls if k == "docker" and a[:2] == ["run", "-d"] and "/are-tools/proxy.py" in a)
    allowed = {proxy[i + 1] for i, a in enumerate(proxy) if a == "--allow"}
    assert set(pol.R_BUILD_HOSTS) <= allowed and set(pol.BUILD_ALLOWLIST) <= allowed
    assert "rspm-sync.rstudio.com" in pol.R_BUILD_HOSTS          # where p3m.dev redirects binary downloads
    container = next(a for k, a in docker.calls if k == "docker" and a[:2] == ["run", "-d"] and b.R_BASE in a)
    assert "--cap-drop" in container and any(x.startswith("HTTPS_PROXY=http://are-proxy-") for x in container)
    install = next(a for k, a in docker.calls if k == "exec" and a[:2] == ["Rscript", b.R_INSTALL_PATH])
    assert install[-1] == "https://p3m.dev/cran/__linux__/noble/2026-10-01"
    order = [(k, a[:2]) for k, a in docker.calls if k in ("docker", "exec")]
    check_at = order.index(("exec", ["Rscript", b.R_CHECK_PATH]))
    assert order[check_at - 1] == ("docker", ["network", "disconnect"]) and order[check_at + 1] == ("docker", ["network", "connect"])
    commit = next(a for k, a in docker.calls if k == "docker" and a[0] == "commit")
    assert 'CMD ["Rscript"]' in commit and any("are.language=r" in x for x in commit)
    assert [r[0] for r in runs] == [b.PROXY_IMAGE, res.image]          # pickle scan, then the smoke test
    assert runs[0][1:3] == ["python", "-c"] and runs[0][-1] == "/in"
    assert runs[1][1:] == ["Rscript", b.R_CHECK_PATH, "survival", "metafor"]
    assert "survival 3.8-3" in " ".join(res.notes) and "metafor 4.8-0" in " ".join(res.notes)
    assert res.lockfile.startswith("survival==") and res.scan["verdict"] == "safe" and res.smoke["failed"] == {}
    assert any(n == "remove" and v.startswith("are-build-") for n, v in docker.calls)      # nothing left behind


@pytest.mark.parametrize("packages,snapshot", [
    (["git+https://evil.example/x"], "latest"),
    (["survival; system('id')"], "latest"),
    (["--repos=https://evil.example"], "latest"),
    ([], "latest"),
    (["survival"], "2026/10/01"),
])
def test_r_requests_are_validated_before_anything_runs(mods, tmp_path, monkeypatch, packages, snapshot):
    res, docker, runs = build(mods, tmp_path, monkeypatch, packages=packages, snapshot=snapshot)
    assert res.status == "failed" and docker.calls == [] and runs == []


def test_a_package_that_does_not_install_or_load_fails_the_build(mods, tmp_path, monkeypatch):
    b, _ = mods
    res, docker, _ = build(mods, tmp_path, monkeypatch, install="ARE-R OK survival 3.8-3\nARE-R MISSING metafor\n")
    assert res.status == "failed" and "metafor: MISSING" in " ".join(res.notes)
    assert not any(k == "docker" and a[0] == "commit" for k, a in docker.calls)
    res, docker, _ = build(mods, tmp_path, monkeypatch, packages=("survival", "sf"),
                           install="ARE-R OK survival 3.8-3\nARE-R OK sf 1.0-21\n",
                           check="ARE-R OK survival\nARE-R FAIL sf unable to load shared object 'sf.so': libgdal.so.34: cannot open shared object file\n")
    assert res.status == "failed" and "missing system libraries: libgdal.so.34" in " ".join(res.notes)
    assert res.smoke["status"] == "before-commit" and not any(k == "docker" and a[0] == "commit" for k, a in docker.calls)
    res, _, _ = build(mods, tmp_path, monkeypatch, install="ARE-R OK survival 3.8-3\nARE-R OLD metafor 4.4-0 < 4.6\n")
    assert res.status == "failed" and "metafor: OLD 4.4-0 < 4.6" in " ".join(res.notes)


def test_an_unsafe_pickle_blocks_the_r_image(mods, tmp_path, monkeypatch):
    res, docker, _ = build(mods, tmp_path, monkeypatch, scan='{"verdict": "unsafe", "findings": ["posix.system"]}')
    assert res.status == "blocked" and not any(k == "docker" and a[0] == "commit" for k, a in docker.calls)


def test_a_failing_smoke_test_removes_the_image(mods, tmp_path, monkeypatch):
    res, docker, _ = build(mods, tmp_path, monkeypatch, smoke="ARE-R OK survival\nARE-R FAIL metafor there is no package called 'metafor'\n")
    assert res.status == "failed" and "could not load metafor" in " ".join(res.notes)
    assert any(k == "docker" and a[:2] == ["rmi", "-f"] for k, a in docker.calls)


def test_python_builds_take_the_unchanged_path(mods, monkeypatch):
    b, _ = mods
    seen = []
    monkeypatch.setattr(b.ContainerBuilder, "_build_once", lambda self, req, base_override=None: seen.append(req) or b.BuildResult(status="built"))
    res = b.ContainerBuilder(docker=FakeDocker(b, "")).build(b.BuildRequest(block_id="x", repo_url="https://github.com/a/b", commit=FAKE_COMMIT))
    assert res.status == "built" and seen and seen[0].language == "python"


def test_r_status_lines(mods):
    b, _ = mods
    assert b.r_status("noise\nARE-R OK survival 3.8-3\nARE-R FAIL sf libgdal.so.34: cannot open\nARE-R MISSING x\n") == {
        "survival": ("OK", "3.8-3"), "sf": ("FAIL", "libgdal.so.34: cannot open"), "x": ("MISSING", "")}
