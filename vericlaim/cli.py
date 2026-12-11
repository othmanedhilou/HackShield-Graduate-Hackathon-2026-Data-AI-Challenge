"""Command line entry point.

    python -m vericlaim.cli run      # decide all claims, write results/
    python -m vericlaim.cli check    # same, then compare with expected-results.json
    python -m vericlaim.cli run --no-yolo   # without the vision model
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import config
from .coordinator import ClaimResult, Pipeline
from .ingest import load_json


def _write_results(results: list[ClaimResult], out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    stores = out_dir / "evidence-stores"
    stores.mkdir(exist_ok=True)
    decisions = [r.decision.model_dump(mode="json") for r in results]
    (out_dir / "decisions.json").write_text(json.dumps(decisions, indent=2, ensure_ascii=False), encoding="utf-8")
    for r in results:
        (stores / f"{r.claim_id}.json").write_text(
            json.dumps(r.store.schema_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
    example = next((d for d in decisions if d["claim_id"] == "CLM-SYN-001"), decisions[0] if decisions else None)
    if example:
        (out_dir / "example-decision.json").write_text(json.dumps(example, indent=2, ensure_ascii=False), encoding="utf-8")


def _print_table(results: list[ClaimResult]) -> None:
    print(f"{'claim':<14}{'decision':<14}{'route':<14}{'fraud':<12}{'amount':>9}  citations")
    for r in results:
        d = r.decision
        amount = f"{d.eligible_amount_eur:g}" if d.eligible_amount_eur is not None else "-"
        clauses = [c for c in d.citations if c.startswith("C-")]
        print(f"{d.claim_id:<14}{d.decision:<14}{d.route:<14}{d.fraud_risk + f' {d.fraud_score:.2f}':<12}{amount:>9}  {', '.join(clauses)}")


def _check(results: list[ClaimResult], expected_path: Path) -> int:
    expected = {e["claim_id"]: e for e in load_json(expected_path)}
    failures = 0
    print("\nComparison with", expected_path.name)
    for r in results:
        exp = expected.get(r.claim_id)
        if not exp:
            continue
        d = r.decision
        problems = []
        if d.decision != exp["coverage_decision"]:
            problems.append(f"decision {d.decision} != {exp['coverage_decision']}")
        if d.route != exp["route"]:
            problems.append(f"route {d.route} != {exp['route']}")
        if d.fraud_risk != exp["fraud_risk"]:
            problems.append(f"fraud_risk {d.fraud_risk} != {exp['fraud_risk']}")
        missing = [c for c in exp["required_citations"] if c not in d.citations]
        if missing:
            problems.append(f"missing citations {missing}")
        failures += bool(problems)
        print(f"  {'PASS' if not problems else 'FAIL'} {r.claim_id}" + (": " + "; ".join(problems) if problems else ""))
    print(f"{len(expected) - failures}/{len(expected)} cases match")
    return 1 if failures else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="vericlaim", description="Traceable auto-claim decisions")
    parser.add_argument("command", choices=["run", "check"])
    parser.add_argument("--claims", type=Path, default=config.DEFAULT_CLAIMS)
    parser.add_argument("--policies", type=Path, default=config.DEFAULT_POLICIES)
    parser.add_argument("--contract", type=Path, default=config.DEFAULT_CONTRACT)
    parser.add_argument("--expected", type=Path, default=config.DEFAULT_EXPECTED)
    parser.add_argument("--out", type=Path, default=config.RESULTS_DIR)
    parser.add_argument("--no-yolo", action="store_true", help="do not use the vision model")
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):  # Windows consoles default to cp1252
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    pipe, claims = Pipeline.from_files(args.claims, args.policies, args.contract, use_yolo=not args.no_yolo)
    results = pipe.run_all(claims)
    _write_results(results, args.out)
    _print_table(results)
    print(f"\nResults written to {args.out}")
    if args.command == "check":
        return _check(results, args.expected)
    return 0


if __name__ == "__main__":
    sys.exit(main())
