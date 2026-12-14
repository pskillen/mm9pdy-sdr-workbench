import json
import shutil
import subprocess
from pathlib import Path

import pytest


def test_recent_projects_cutoff_and_order():
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    module = Path(__file__).resolve().parents[1] / "web" / "project-model.js"
    script = f'''import {{ recentProjects }} from "{module}";
const now = Date.parse("2026-12-14T12:00:00Z");
const ago = (days) => new Date(now - days * 86400000).toISOString();
console.log(JSON.stringify(recentProjects([
  {{id:"old", last_used:ago(7)}}, {{id:"recent", last_used:ago(6)}},
  {{id:"current", current:true, last_used:null}}, {{id:"newer", last_used:ago(1)}},
  {{id:"never", last_used:null}}
], now).map((row) => row.id)));'''
    result = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, check=True)
    assert json.loads(result.stdout) == ["current", "newer", "recent"]
