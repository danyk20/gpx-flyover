"""Record the public contract of gpxflyover in tests/contract_snapshot.json.

Run after an intentional contract change: uv run --frozen python scripts/snapshot_contracts.py
tests/test_contracts.py rebuilds the same dict with build_snapshot() and compares it to the JSON file.
"""

from __future__ import annotations

import ast
import dataclasses
import importlib
import inspect
import json
import logging
import sys
from enum import Enum
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
PKG_DIR = ROOT / "src" / "gpxflyover"
SNAPSHOT_PATH = ROOT / "tests" / "contract_snapshot.json"

# every module listed in docs/plan/02-module-api.md, plus the four frozen contract files
MODULES: tuple[str, ...] = (
    "gpxflyover.models",
    "gpxflyover.config",
    "gpxflyover.render.base",
    "gpxflyover.hud.base",
    "gpxflyover.geo",
    "gpxflyover.smoothing",
    "gpxflyover.io.gpx_reader",
    "gpxflyover.processing.clean",
    "gpxflyover.processing.metrics",
    "gpxflyover.timeline",
    "gpxflyover.frames",
    "gpxflyover.camera.rig",
    "gpxflyover.camera.shots",
    "gpxflyover.camera.planner",
    "gpxflyover.camera.director",
    "gpxflyover.camera.occlusion",
    "gpxflyover.enrich.osm_labels",
    "gpxflyover.enrich.timezone",
    "gpxflyover.enrich.photos",
    "gpxflyover.render.fake",
    "gpxflyover.render.cesium.server",
    "gpxflyover.render.cesium.providers",
    "gpxflyover.render.cesium.renderer",
    "gpxflyover.hud.units",
    "gpxflyover.hud.fonts",
    "gpxflyover.hud.theme",
    "gpxflyover.hud.widgets.stats",
    "gpxflyover.hud.widgets.title",
    "gpxflyover.hud.widgets.photo_card",
    "gpxflyover.hud.widgets.elevation",
    "gpxflyover.hud.widgets.minimap",
    "gpxflyover.hud.layouts",
    "gpxflyover.hud.compositor",
    "gpxflyover.video.encoder",
    "gpxflyover.workdir",
    "gpxflyover.pipeline",
    "gpxflyover.cli",
)

# CLI command functions are registered with @app.command / @app.callback; only parse_set_options and main are recorded.
_SKIP_DECORATED_BY = "app"


def _module_file(modname: str) -> Path:
    rel = modname.removeprefix("gpxflyover.").replace(".", "/")
    return PKG_DIR / f"{rel}.py"


def _top_level_names(path: Path) -> tuple[list[str], list[str], list[str]]:
    """(constants, classes, functions) declared at module level in the source, public names only."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    constants: list[str] = []
    classes: list[str] = []
    functions: list[str] = []
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and not node.name.startswith("_"):
            classes.append(node.name)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not node.name.startswith("_"):
            if _is_cli_command(node):
                continue
            functions.append(node.name)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and not target.id.startswith("_"):
                    constants.append(target.id)
        elif (
            isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and not node.target.id.startswith("_")
        ):
            constants.append(node.target.id)
    return sorted(set(constants)), sorted(set(classes)), sorted(set(functions))


def _is_cli_command(node: ast.AST) -> bool:
    for dec in getattr(node, "decorator_list", []):
        target = dec.func if isinstance(dec, ast.Call) else dec
        if (
            isinstance(target, ast.Attribute)
            and isinstance(target.value, ast.Name)
            and target.value.id == _SKIP_DECORATED_BY
        ):
            return True
    return False


def _class_members(cls: type) -> dict[str, Any]:
    members: dict[str, Any] = {}
    if dataclasses.is_dataclass(cls):
        members["fields"] = {f.name: str(f.type) for f in dataclasses.fields(cls)}
    elif hasattr(cls, "model_fields"):  # pydantic v2 model
        members["fields"] = {name: str(f.annotation) for name, f in cls.model_fields.items()}
    if issubclass(cls, Enum):
        members["members"] = {m.name: str(m.value) for m in cls}
    methods: dict[str, str] = {}
    for name, value in vars(cls).items():
        if name != "__init__" and name.startswith("_"):
            continue
        if isinstance(value, property):
            methods[name] = "property"
        elif inspect.isfunction(value):
            methods[name] = str(inspect.signature(value))
    if methods:
        members["methods"] = dict(sorted(methods.items()))
    return members


def snapshot_module(modname: str) -> dict[str, Any]:
    module = importlib.import_module(modname)
    constants, classes, functions = _top_level_names(_module_file(modname))
    out: dict[str, Any] = {}
    # module loggers (logging.getLogger(__name__), required by the agent protocol) are not part of the contract
    constants = [name for name in constants if not isinstance(getattr(module, name), logging.Logger)]
    if constants:
        out["constants"] = {name: type(getattr(module, name)).__name__ for name in constants}
    if functions:
        out["functions"] = {name: str(inspect.signature(getattr(module, name))) for name in functions}
    if classes:
        out["classes"] = {name: _class_members(getattr(module, name)) for name in classes}
    return out


def build_snapshot() -> dict[str, Any]:
    """Public contract of every module in MODULES, with sorted keys."""
    return {modname: snapshot_module(modname) for modname in sorted(MODULES)}


def main() -> None:
    sys.path.insert(0, str(ROOT / "src"))
    snapshot = build_snapshot()
    SNAPSHOT_PATH.parent.mkdir(parents=True, exist_ok=True)
    SNAPSHOT_PATH.write_text(json.dumps(snapshot, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {SNAPSHOT_PATH} ({len(snapshot)} modules)")


if __name__ == "__main__":
    main()
