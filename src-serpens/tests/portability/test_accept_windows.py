import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest


@pytest.mark.skipif(sys.platform != "win32", reason="Requires a Windows account")
def test_artifact_only_records_hashes_without_installing(tmp_path):
    powershell = shutil.which("pwsh") or shutil.which("powershell")
    if powershell is None:
        pytest.skip("PowerShell is required for the acceptance driver")
    driver = Path(__file__).resolve().parents[3] / "scripts" / "accept-windows.ps1"
    candidate = tmp_path / "tagfile test candidate.exe"
    candidate.write_bytes(b"synthetic installer used for report verification")
    jobs = tmp_path / "jobs.json"
    jobs.write_text(json.dumps([
        {"id": "job-1", "kind": "sync", "status": "completed", "duration_ms": 50, "result": "excluded"},
    ]), encoding="utf-8")
    output = tmp_path / "acceptance output"
    run = subprocess.run(
        [powershell, "-NoProfile", "-File", str(driver), "-Mode", "isolation",
         "-Installer", str(candidate), "-Output", str(output), "-JobEvidence", str(jobs), "-DeviceLabel", "device-a"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=25,
    )
    assert run.returncode == 0, run.stdout + run.stderr
    (report_path,) = output.glob("*/report.json")
    report = json.loads(report_path.read_text(encoding="utf-8-sig"))
    assert report["mode"] == "isolation"
    assert report["artifacts"]["installer"]["sha256"] == hashlib.sha256(candidate.read_bytes()).hexdigest()
    assert report["checks"]["installed"] == "pending"
    assert report["journey"]["two_device"] == "pending"
    assert report["engine"] is None
    assert len(report["samples"]) == 3
    assert report["device"] == "device-a"
    assert report["jobs"] == [{"id": "job-1", "kind": "sync", "status": "completed", "duration_ms": 50}]
