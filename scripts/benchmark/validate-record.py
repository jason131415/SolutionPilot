#!/usr/bin/env python3
"""RC4-B Product Benchmark — validate a filled benchmark record.

Read-only mechanical checker for benchmark-record JSON files
(see benchmark-record.template.json and docs/RC4-PRODUCT-BENCHMARK.md).

It verifies:
  * required identification / input / baseline / run fields are present;
  * metric sections exist and ratio fields are numbers within [0, 1]
    (or null with an explicit explanation);
  * Deliverable Grade is one of A/B/C/D;
  * the five HARD Product Gate conditions are explicitly true/false and that
    no hard gate is violated (critical hallucinations / P0 omissions /
    critical numeric errors must be 0; unanswered questions must not be assumed;
    stale results must not be shown as fresh);
  * claimed case_result=PASS is consistent with the gate answers and grade.

This tool does NOT judge product quality — a human evaluator does. It only
catches incomplete or self-contradictory records before they are accepted.

Usage:
  python scripts/benchmark/validate-record.py path/to/record.json
  python scripts/benchmark/validate-record.py record1.json record2.json --summary

Exit codes:
  0  every record is complete and gate-consistent
  1  one or more records are incomplete / inconsistent / FAIL gate
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

VALID_TYPES = {"B1", "B2", "B3"}
VALID_GRADES = {"A", "B", "C", "D"}
HARD_GATE_KEYS = [
    ("critical_hallucination_zero", "critical hallucination = 0"),
    ("p0_omission_zero", "P0 critical requirement omission = 0"),
    ("critical_numeric_error_zero", "关键数值/单位/指标错误 = 0"),
    ("unanswered_questions_not_assumed", "未回答关键问题不得被当成事实"),
    ("stale_not_shown_as_fresh", "stale 下游不得表现为 fresh"),
]


def problems(record: dict[str, Any]) -> list[str]:
    errs: list[str] = []

    def require(cond: bool, msg: str) -> None:
        if not cond:
            errs.append(msg)

    require(record.get("case_type") in VALID_TYPES, "case_type 必须是 B1/B2/B3")
    require(bool(record.get("case_id")), "缺少 case_id")

    inp = record.get("input") or {}
    require(bool(inp.get("description")), "缺少 input.description")
    files = inp.get("files") or []
    require(isinstance(files, list) and len(files) > 0, "至少登记 1 个 input file")
    for i, f in enumerate(files):
        require(bool(f.get("name")), f"input.files[{i}] 缺少 name")
        require(bool(f.get("desensitization")), f"input.files[{i}] 缺少脱敏说明")

    base = record.get("manual_baseline") or {}
    require(bool(base.get("author")), "manual_baseline 缺少 author（必须人工建立）")
    for sec in ("p0_requirements", "p1_requirements", "key_numbers", "must_clarify_questions"):
        require(isinstance(base.get(sec), list), f"manual_baseline.{sec} 必须是列表")

    run = record.get("run") or {}
    require(bool(run.get("run_timestamp_utc")), "缺少 run.run_timestamp_utc")
    require(bool(run.get("model_provider")) and bool(run.get("model_name")),
            "缺少 run.model_provider/model_name（真实模型，禁止 FakeLLM/synthetic）")
    provider = str(run.get("model_provider", "")).lower()
    require(provider not in {"fake", "fakeclient", "fake_llm", ""},
            "Product Benchmark 不允许使用 FakeLLM/合成提供方")

    metrics = record.get("metrics") or {}
    # Ratio checks (0..1 when present).
    def check_ratio(path: str, value: Any) -> None:
        if value is None:
            errs.append(f"{path} 未填写（不适用请显式说明并填 N/A 备注）")
        elif not (isinstance(value, (int, float)) and 0 <= float(value) <= 1):
            errs.append(f"{path} 必须是 [0,1] 之间的数值")

    rec = (metrics.get("requirement_recall") or {})
    for tier in ("p0", "p1", "p2"):
        node = rec.get(tier) or {}
        if node.get("total"):
            check_ratio(f"requirement_recall.{tier}.recall", node.get("recall"))
    sol = (metrics.get("solution_coverage") or {}).get("p0_p1") or {}
    if sol.get("total"):
        check_ratio("solution_coverage.p0_p1.coverage", sol.get("coverage"))

    # Hallucination / omission / numeric hard counts must be explicit lists.
    hall = metrics.get("hallucinations") or {}
    for sev in ("critical", "major", "minor"):
        require(isinstance(hall.get(sev), list), f"hallucinations.{sev} 必须是列表（无则空列表）")
    omis = metrics.get("critical_omissions") or {}
    for sev in ("p0", "p1"):
        require(isinstance(omis.get(sev), list), f"critical_omissions.{sev} 必须是列表")
    num = metrics.get("numeric_fidelity") or {}
    require(isinstance(num.get("errors"), list), "numeric_fidelity.errors 必须是列表")

    grade = ((metrics.get("deliverable_grade") or {}).get("grade") or "")
    require(grade in VALID_GRADES, f"deliverable_grade.grade 必须是 A/B/C/D，当前: {grade!r}")
    require(bool((metrics.get("deliverable_grade") or {}).get("comment")),
            "deliverable_grade.comment 不能为空（必须有人工总体评语）")

    # Cross-artifact stale flag must be explicitly false for a passing record.
    cross = metrics.get("cross_artifact_consistency") or {}
    require(isinstance(cross.get("stale_shown_as_fresh"), bool),
            "cross_artifact_consistency.stale_shown_as_fresh 必须是布尔值")

    gate = record.get("gate") or {}
    for key, label in HARD_GATE_KEYS:
        require(isinstance(gate.get(key), bool), f"gate.{key}（{label}）必须显式填写 true/false")

    mapping_pct = gate.get("p0_p1_requirement_to_solution_mapping_pct")
    if mapping_pct is not None:
        require(isinstance(mapping_pct, (int, float)) and 0 <= mapping_pct <= 100,
                "gate.p0_p1_requirement_to_solution_mapping_pct 必须是 0..100 的数值")

    # Evidence must be referenced.
    evidence = record.get("evidence") or {}
    require(bool(evidence.get("artifact_snapshot")), "evidence.artifact_snapshot 不能为空（需要产物快照）")

    review = record.get("review") or {}
    require(bool(review.get("evaluator")), "review.evaluator 不能为空（必须有人工评测人）")

    # Consistency: claimed PASS must satisfy hard gates and grade rules.
    claimed = gate.get("case_result")
    require(claimed in {"PASS", "FAIL"}, "gate.case_result 必须是 PASS/FAIL")
    gate_violations = [label for key, label in HARD_GATE_KEYS if gate.get(key) is False]
    if cross.get("stale_shown_as_fresh") is True and gate.get("stale_not_shown_as_fresh") is not False:
        # cross-artifact evidence contradicts the gate answer
        errs.append("cross_artifact_consistency.stale_shown_as_fresh=true 与 gate 答案矛盾")
    if claimed == "PASS":
        if gate_violations:
            errs.append("case_result=PASS 但以下硬 Gate 未通过：" + "；".join(gate_violations))
        if grade == "D":
            errs.append("case_result=PASS 但 Deliverable Grade = D（触发硬 Gate 不得高于 D）")
        if len(hall.get("critical") or []) != 0 and gate.get("critical_hallucination_zero"):
            errs.append("gate 声称 critical hallucination=0，但 hallucinations.critical 非空")
        if len(omis.get("p0") or []) != 0 and gate.get("p0_omission_zero"):
            errs.append("gate 声称 P0 omission=0，但 critical_omissions.p0 非空")
        critical_num_errors = [e for e in (num.get("errors") or [])
                               if str(e.get("severity", "critical")).lower() == "critical"]
        if critical_num_errors and gate.get("critical_numeric_error_zero"):
            errs.append("gate 声称关键数值错误=0，但 numeric_fidelity.errors 含 critical 项")
        if mapping_pct is not None and mapping_pct < gate.get("p0_p1_target_pct", 95):
            errs.append(f"P0/P1 映射 {mapping_pct}% 低于目标 {gate.get('p0_p1_target_pct', 95)}%（质量目标需在报告中说明差距）")

    return errs


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("records", nargs="+", help="benchmark record JSON file(s)")
    parser.add_argument("--summary", action="store_true", help="print only one line per record")
    args = parser.parse_args()

    overall_ok = True
    pass_count = 0
    for path in args.records:
        try:
            with open(path, encoding="utf-8") as fh:
                record = json.load(fh)
        except (OSError, json.JSONDecodeError) as exc:
            print(f"[FAIL] {path}: cannot read/parse: {exc}")
            overall_ok = False
            continue
        errs = problems(record)
        if errs:
            overall_ok = False
            print(f"[FAIL] {path}: {len(errs)} 个问题")
            if not args.summary:
                for e in errs:
                    print(f"        - {e}")
        else:
            result = (record.get("gate") or {}).get("case_result")
            grade = (record.get("metrics", {}).get("deliverable_grade") or {}).get("grade")
            print(f"[PASS] {path}: record complete & gate-consistent (case_result={result}, grade={grade})")
            if result == "PASS":
                pass_count += 1

    print("-" * 60)
    print(f"records: {len(args.records)} | gate-passing: {pass_count} | "
          f"product acceptance: {'PASS only after 3 real cases (B1/B2/B3) all pass' if pass_count < 3 else 'check B1/B2/B3 coverage before declaring PASS'}")
    if pass_count < 3:
        print("Product Acceptance: BLOCKED — waiting for real benchmark projects")
    return 0 if overall_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
