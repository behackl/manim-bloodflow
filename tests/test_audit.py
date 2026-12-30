import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.parametrize("missing", ["Other/0000.npz", "Animation/0001.npz"])
def test_partial_audit_rejects_missing_baseline_data(tmp_path, missing):
    capture = tmp_path / "capture"
    baseline = tmp_path / "baseline"
    for root in (capture, baseline):
        case = root / "group" / "Animation"
        case.mkdir(parents=True)
        (case / "0000.npz").touch()
    extra = baseline / "group" / missing
    extra.parent.mkdir(exist_ok=True)
    extra.touch()

    report = Path(__file__).resolve().parents[1] / "tools" / "audit_report.py"
    result = subprocess.run(
        [sys.executable, report, capture, "--partial", "--baseline", baseline],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 2
    assert "differs from baseline" in result.stderr
    assert not capture.with_suffix(".json").exists()
