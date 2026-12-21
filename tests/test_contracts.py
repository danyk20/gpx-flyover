"""The public contract must match tests/contract_snapshot.json (regenerate with scripts/snapshot_contracts.py)."""

from __future__ import annotations

import difflib
import json
import runpy
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "scripts" / "snapshot_contracts.py"
SNAPSHOT = REPO_ROOT / "tests" / "contract_snapshot.json"


def test_contract_snapshot_matches() -> None:
    assert SNAPSHOT.is_file(), "tests/contract_snapshot.json missing: run scripts/snapshot_contracts.py"
    build_snapshot = runpy.run_path(str(SCRIPT), run_name="snapshot_contracts")["build_snapshot"]
    current = json.dumps(build_snapshot(), sort_keys=True, indent=2)
    recorded = json.dumps(json.loads(SNAPSHOT.read_text(encoding="utf-8")), sort_keys=True, indent=2)
    if current != recorded:
        diff = "\n".join(
            difflib.unified_diff(recorded.splitlines(), current.splitlines(), "recorded", "current", lineterm="")
        )
        raise AssertionError("public contract changed; if intended, rerun scripts/snapshot_contracts.py\n" + diff)
