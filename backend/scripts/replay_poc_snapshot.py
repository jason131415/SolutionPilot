"""Read-only offline PoC replay from an exported project snapshot directory.

Usage: python scripts/replay_poc_snapshot.py PATH_TO_RUN
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.poc_generator import generate_poc, select_poc_eligible_requirements  # noqa: E402


def _load(directory: Path, name: str):
    return json.loads((directory / f"{name}.json").read_text(encoding="utf-8"))


def _objects(items):
    return [SimpleNamespace(**item) for item in items]


def replay(directory: Path) -> dict:
    project = SimpleNamespace(**_load(directory, "project"))
    requirements = _objects(_load(directory, "requirements"))
    blueprint_export = _load(directory, "blueprint")
    blueprint = SimpleNamespace(**blueprint_export["blueprint"]) if blueprint_export.get("blueprint") else None
    ai_design_data = _load(directory, "ai-design")
    ai_design = SimpleNamespace(**ai_design_data) if ai_design_data else None
    result = generate_poc(
        project, requirements, blueprint, [], ai_design, [],
        customer_inputs=_objects(_load(directory, "inputs")),
        clarifications=_objects(_load(directory, "clarifications")),
    )
    authorized = {rid for item in result["integrations"] for rid in item["related_requirement_ids"]}
    _, excluded = select_poc_eligible_requirements(requirements, authorized)
    result["total_requirements"] = len(requirements)
    result["contract_validation_dispositions"] = [
        {"code": r.code, "title": r.title, "disposition": excluded.get(str(r.id), "poc_executable")}
        for r in requirements
        if re.search(r"故障|修复周期|7\s*[*x×]\s*24|等保整改|等级保护整改", r.title)
    ]
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("snapshot_dir", type=Path)
    args = parser.parse_args()
    result = replay(args.snapshot_dir)
    sys.stdout.write(json.dumps({
        "total_requirements": result["total_requirements"],
        "test_case_count": len(result["test_cases"]),
        "coverage_summary": result["coverage_summary"],
        "contract_validation_dispositions": result["contract_validation_dispositions"],
        "environment": result["environment"],
        "integrations": result["integrations"],
        "numeric_cases": [
            {key: case[key] for key in ("scenario", "target", "target_basis",
                                        "related_requirement_ids")}
            for case in result["test_cases"] if any(ch.isdigit() for ch in case["target"])
        ],
    }, ensure_ascii=False, indent=2) + "\n")
