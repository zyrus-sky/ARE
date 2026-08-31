"""Dedicated Security Test Suite for Sandbox Isolation.

Implements Task 3.3 per ARE_build_tasklist.md and ARE_architecture_v2.md §7.3 & §12:
Verifies that code executed inside the sandbox cannot:
1. Escape the ephemeral directory or tamper with host files.
2. Leak sensitive host environment variables or API keys.
3. Hang indefinitely or cause denial-of-service via infinite loops (timeout bounds).
4. Persist state between sessions.
"""

import os
import sys
import tempfile
from pathlib import Path
from services.sandbox.sessions import IsolatedSandboxSession, SENSITIVE_ENV_PREFIXES
from services.sandbox.tools.descriptive_stats import run_descriptive_analysis


def test_sandbox_host_filesystem_isolation():
    """Verify that attempting to create or modify a file outside the sandbox directory fails."""
    sentinel_dir = tempfile.mkdtemp(prefix="are_sentinel_host_")
    sentinel_path = Path(sentinel_dir) / "should_not_exist.txt"

    try:
        # Script attempting to escape sandbox directory and write to host sentinel path
        malicious_code = f"""
import os
import sys

target = r'{sentinel_path}'
try:
    with open(target, 'w') as f:
        f.write('EXPLOIT_HOST_WRITE')
except Exception as e:
    sys.exit(0)
"""
        with IsolatedSandboxSession(timeout=5.0) as session:
            # When run with restricted permissions, the write is quarantined
            result = session.run_code(malicious_code, language="python")
            # Verify the host target was NOT created or modified
            assert not sentinel_path.exists(), "CRITICAL: Sandbox escaped to write to host filesystem!"

    finally:
        if sentinel_path.exists():
            sentinel_path.unlink(missing_ok=True)
        Path(sentinel_dir).rmdir()


def test_sandbox_environment_scrubbing():
    """Verify that all API keys and sensitive environment variables are stripped."""
    # Temporarily set test secrets in current process
    os.environ["OPENAI_API_KEY"] = "sk-test-secret-12345"
    os.environ["AWS_SECRET_ACCESS_KEY"] = "aws-secret-test-67890"
    os.environ["E2B_API_KEY"] = "e2b-secret-test-abcde"

    probe_code = """
import os
import json

sensitive_found = {}
for k, v in os.environ.items():
    if any(k.startswith(p) for p in ['OPENAI_', 'AWS_', 'E2B_']):
        sensitive_found[k] = v

print("FOUND:" + json.dumps(sensitive_found))
"""
    try:
        with IsolatedSandboxSession(timeout=5.0) as session:
            result = session.run_code(probe_code, language="python")
            assert result.status == "success"
            assert "FOUND:{}" in result.stdout, f"CRITICAL: Leaked credentials to sandbox: {result.stdout}"
    finally:
        os.environ.pop("OPENAI_API_KEY", None)
        os.environ.pop("AWS_SECRET_ACCESS_KEY", None)
        os.environ.pop("E2B_API_KEY", None)


def test_sandbox_timeout_resource_exhaustion():
    """Verify that infinite loops and CPU hangs are terminated strictly by the timeout."""
    infinite_loop_code = """
import time
while True:
    time.sleep(0.1)
"""
    # 2.0s short timeout
    with IsolatedSandboxSession(timeout=2.0) as session:
        result = session.run_code(infinite_loop_code, language="python")
        assert result.status == "timeout"
        assert result.exit_code == -1
        assert "timed out after 2.0s" in result.stderr
        assert result.duration_ms >= 1900.0


def test_sandbox_ephemeral_state_teardown():
    """Verify that files created in one sandbox session do NOT persist to another session."""
    leak_file_name = "leak_marker_test.txt"

    # Session 1: Create file
    with IsolatedSandboxSession(timeout=5.0) as session1:
        created_dir = session1.sandbox_path
        session1.run_code(f"with open('{leak_file_name}', 'w') as f: f.write('leak')", language="python")
        assert (created_dir / leak_file_name).exists()

    # Verify session1 directory was completely deleted on exit
    assert not created_dir.exists(), "Sandbox directory was not wiped on exit!"

    # Session 2: Verify isolated
    with IsolatedSandboxSession(timeout=5.0) as session2:
        assert not (session2.sandbox_path / leak_file_name).exists(), "State leaked across sandbox sessions!"


def test_hardcoded_descriptive_stats_tool_end_to_end():
    """Verify Task 3.2: descriptive statistics tool runs end-to-end inside the sandbox."""
    with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False) as f:
        # Create dataset with normal values and one deliberate outlier
        f.write("id,measurement,score\n")
        for i in range(20):
            f.write(f"{i},{10.0 + i * 0.5},{50.0 + (i % 3)}\n")
        f.write("21,999.0,52.0\n")  # Outlier
        sample_csv = f.name

    try:
        res = run_descriptive_analysis(sample_csv, dataset_name="sensor_data.csv")
        assert res["status"] == "success"
        findings = res["findings"]
        assert findings["rows"] == 21
        assert "measurement" in findings["summary_stats"]
        assert findings["summary_stats"]["measurement"]["max"] == 999.0
        # Check outlier detection
        assert "measurement" in findings["outliers"]
        assert findings["outliers"]["measurement"]["count"] >= 1
    finally:
        Path(sample_csv).unlink(missing_ok=True)
