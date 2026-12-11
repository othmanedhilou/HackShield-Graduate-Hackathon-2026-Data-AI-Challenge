"""Measure VeriClaim on a labelled claim set (the metrics of RESULTS_EXPECTATIONS.md).

    python scripts/evaluate.py dev                 # the 4 official cases
    python scripts/evaluate.py heldout             # the frozen held-out set (needs descriptions)
    python scripts/evaluate.py dev --no-yolo       # without the vision model

Writes results/metrics-<set>.json (all numbers) and results/metrics-<set>.md
(tables for the README and the report). Also runs the degraded modes
(no vision model, photos removed, documents removed) to show the behaviour
when an input is unavailable.
"""

from __future__ import annotations

import argparse
import copy
import csv
import json
import statistics
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from vericlaim import config  # noqa: E402
from vericlaim.citations import check_decision  # noqa: E402
from vericlaim.consistency import primary_quote  # noqa: E402
from vericlaim.coordinator import ClaimResult, Pipeline  # noqa: E402
from vericlaim.ingest import load_claims, load_contract, load_json, load_policies  # noqa: E402

SETS = {
    "dev": {"claims": config.SYNTHETIC_DIR / "claims.json", "policies": config.SYNTHETIC_DIR / "policies.json",
            "expected": config.SYNTHETIC_DIR / "expected-results.json"},
    "heldout": {"claims": config.DATA_DIR / "heldout" / "claims.json",
                "policies": config.DATA_DIR / "heldout" / "policies.json",
                "expected": config.DATA_DIR / "heldout" / "expected-results.json",
                "scenarios": config.DATA_DIR / "heldout" / "scenarios.json"},
}
ROUTES = ["automatic", "human_review", "fraud_review"]
DECISIONS = ["covered", "not_covered", "undetermined"]


def run_set(claims: list[dict], policies_path: Path, base_dir: Path, use_yolo: bool,
            crashes: list[str] | None = None) -> tuple[list[ClaimResult], list[float]]:
    pipe = Pipeline(load_policies(policies_path), load_contract(config.DEFAULT_CONTRACT), base_dir, use_yolo=use_yolo)
    results, wall = [], []
    for c in claims:
        t0 = time.perf_counter()
        try:
            results.append(pipe.run_claim(c))
        except Exception as exc:  # a crash is a finding, not a reason to stop measuring
            if crashes is None:
                raise
            crashes.append(f"{c.get('claim_id')}: {exc.__class__.__name__}: {exc}")
            continue
        wall.append((time.perf_counter() - t0) * 1000)
    return results, wall


def _prf(tp: int, fp: int, fn: int) -> dict[str, float | None]:
    p = tp / (tp + fp) if tp + fp else None
    r = tp / (tp + fn) if tp + fn else None
    f = 2 * p * r / (p + r) if p and r else (0.0 if p is not None and r is not None else None)
    return {"precision": p, "recall": r, "f1": f, "tp": tp, "fp": fp, "fn": fn}


def _extraction_truth(name: str, expected: dict[str, dict]) -> dict[str, dict]:
    """Ground truth for extracted fields, when known."""
    truth: dict[str, dict] = {}
    if name == "dev":  # the official sample quote used by cases 001, 003, 004
        for cid in ("CLM-SYN-001", "CLM-SYN-003", "CLM-SYN-004"):
            truth[cid] = {"quote_amount": 1850.0, "quote_date": "2026-11-18"}
    elif "scenarios" in SETS[name] and SETS[name]["scenarios"].is_file():
        spec = load_json(SETS[name]["scenarios"])
        for sc in spec["scenarios"]:
            q = sc.get("quote")
            if q and q.get("format") != "scanned_pdf":
                truth[sc["id"]] = {"quote_amount": expected[sc["id"]]["quote_total_ttc_eur"], "quote_date": q["date"]}
    return truth


def compute(name: str, results: list[ClaimResult], wall_ms: list[float], expected: dict[str, dict]) -> dict[str, Any]:
    rows = []
    for r in results:
        d, e = r.decision, expected.get(r.claim_id)
        if not e:
            continue
        rows.append((r, d, e))
    n = len(rows)

    decision_ok = sum(d.decision == e["coverage_decision"] for _, d, e in rows)
    route_ok = sum(d.route == e["route"] for _, d, e in rows)
    both_ok = sum(d.decision == e["coverage_decision"] and d.route == e["route"] for _, d, e in rows)
    risk_ok = sum(d.fraud_risk == e["fraud_risk"] for _, d, e in rows)
    cites_ok = sum(all(c in d.citations for c in e["required_citations"]) for _, d, e in rows)
    invalid_cites = sum(bool(check_decision(d, r.store)) for r, d, _ in rows)
    payout_rows = [(d, e) for _, d, e in rows if e.get("eligible_amount_eur") is not None or e["coverage_decision"] == "covered"]
    payout_ok = sum(d.eligible_amount_eur is not None and e.get("eligible_amount_eur") is not None
                    and abs(d.eligible_amount_eur - e["eligible_amount_eur"]) < 0.01 for d, e in payout_rows)

    route_cm = {a: {p: 0 for p in ROUTES} for a in ROUTES}
    decision_cm = {a: {p: 0 for p in DECISIONS} for a in DECISIONS}
    for _, d, e in rows:
        route_cm[e["route"]][d.route] += 1
        decision_cm[e["coverage_decision"]][d.decision] += 1
    per_route = {}
    for rt in ROUTES:
        tp = route_cm[rt][rt]
        fp = sum(route_cm[a][rt] for a in ROUTES if a != rt)
        fn = sum(route_cm[rt][p] for p in ROUTES if p != rt)
        per_route[rt] = _prf(tp, fp, fn)

    # Fraud as a binary task: was the claim sent to fraud review when it should have been?
    tp = sum(d.route == "fraud_review" and e["route"] == "fraud_review" for _, d, e in rows)
    fp = sum(d.route == "fraud_review" and e["route"] != "fraud_review" for _, d, e in rows)
    fn = sum(d.route != "fraud_review" and e["route"] == "fraud_review" for _, d, e in rows)
    tn = n - tp - fp - fn
    fraud = _prf(tp, fp, fn) | {"tn": tn, "threshold": config.FRAUD_REVIEW_THRESHOLD,
                                "confusion_matrix": {"actual_fraud": {"flagged": tp, "not_flagged": fn},
                                                     "actual_not_fraud": {"flagged": fp, "not_flagged": tn}}}
    fraud["false_positives"] = [{"claim_id": d.claim_id, "score": d.fraud_score, "signals": d.fraud_signals}
                                for _, d, e in rows if d.route == "fraud_review" and e["route"] != "fraud_review"]
    fraud["false_negatives"] = [{"claim_id": d.claim_id, "score": d.fraud_score, "signals": d.fraud_signals}
                                for _, d, e in rows if d.route != "fraud_review" and e["route"] == "fraud_review"]
    scores_pos = [d.fraud_score for _, d, e in rows if e["route"] == "fraud_review"]
    scores_neg = [d.fraud_score for _, d, e in rows if e["route"] != "fraud_review"]
    fraud["score_distribution"] = {"expected_fraud": sorted(scores_pos), "expected_not_fraud": sorted(scores_neg),
                                   "histogram": dict(sorted(Counter(round(d.fraud_score, 1) for _, d, _ in rows).items()))}

    truth = _extraction_truth(name, expected)
    ext = {"quote_amount": [0, 0], "quote_date": [0, 0]}
    for r, d, _ in rows:
        t = truth.get(r.claim_id)
        if not t:
            continue
        q = primary_quote(r.store)
        got_amount = q["amount"].attributes.get("amount_eur") if q["amount"] else None
        got_date = q["date"].attributes.get("quote_date") if q["date"] else None
        ext["quote_amount"][1] += 1
        ext["quote_amount"][0] += got_amount is not None and abs(got_amount - t["quote_amount"]) < 0.01
        ext["quote_date"][1] += 1
        ext["quote_date"][0] += got_date == t["quote_date"]

    step_fail = Counter()
    for r, _, _ in rows:
        for err in r.store.errors:
            if err.state in ("extraction_failed", "low_quality", "invalid_input"):
                step_fail[err.step] += 1
    claims_per_step_fail = {k: round(v / n, 3) for k, v in step_fail.items()}
    agent_ms = defaultdict(list)
    for _, d, _ in rows:
        for k, v in d.timings_ms.items():
            agent_ms[k].append(v)
    p95 = sorted(wall_ms)[max(0, int(round(0.95 * len(wall_ms))) - 1)] if wall_ms else 0.0

    def pct(x: int, total: int) -> float | None:
        return round(x / total, 4) if total else None

    return {
        "set": name, "n_claims": n,
        "decision_accuracy": pct(decision_ok, n), "route_accuracy": pct(route_ok, n),
        "decision_and_route_accuracy": pct(both_ok, n), "fraud_risk_label_accuracy": pct(risk_ok, n),
        "required_citations_present": pct(cites_ok, n),
        "decisions_without_valid_citation": pct(invalid_cites, n),
        "payout_exact_match": pct(payout_ok, len(payout_rows)),
        "human_review_rate": pct(sum(d.route == "human_review" for _, d, _ in rows), n),
        "fraud_review_rate": pct(sum(d.route == "fraud_review" for _, d, _ in rows), n),
        "automatic_rate": pct(sum(d.route == "automatic" for _, d, _ in rows), n),
        "routing": per_route, "route_confusion_matrix": route_cm, "decision_confusion_matrix": decision_cm,
        "fraud": fraud,
        "extraction_exact_match": {k: {"correct": v[0], "total": v[1], "rate": pct(v[0], v[1])} for k, v in ext.items()},
        "schema_errors": sum(len(r.schema_errors) for r, _, _ in rows),
        "citation_invalid_events": sum("citation_invalid" in d.error_states for _, d, _ in rows),
        "error_states": dict(Counter(s for _, d, _ in rows for s in d.error_states)),
        "failure_rate_by_step": claims_per_step_fail,
        "latency_ms": {"mean": round(statistics.mean(wall_ms), 1) if wall_ms else 0.0, "p95": round(p95, 1),
                       "max": round(max(wall_ms), 1) if wall_ms else 0.0,
                       "mean_by_step": {k: round(statistics.mean(v), 1) for k, v in agent_ms.items()}},
        "cost_per_claim_eur": 0.0,
        "cost_note": "No paid API: every step runs locally (rules, BM25, optional local YOLO on CPU).",
        "per_claim": [{"claim_id": d.claim_id, "expected": f"{e['coverage_decision']}/{e['route']}/{e['fraud_risk']}",
                       "got": f"{d.decision}/{d.route}/{d.fraud_risk}", "fraud_score": d.fraud_score,
                       "eligible_amount_eur": d.eligible_amount_eur, "expected_amount_eur": e.get("eligible_amount_eur"),
                       "ok": d.decision == e["coverage_decision"] and d.route == e["route"],
                       "reasons": d.reasons} for _, d, e in rows],
    }


def degraded(claims: list[dict], policies: Path, base_dir: Path) -> dict[str, Any]:
    """Behaviour when an input or the model is unavailable: never crash, never pay automatically."""
    image_ext = (".svg", ".jpg", ".jpeg", ".png", ".webp")
    modes = {
        "no_vision_model": (claims, False),
        "photos_removed": ([{**c, "attachments": [a for a in c["attachments"] if not str(a).lower().endswith(image_ext)]}
                            for c in copy.deepcopy(claims)], False),
        "documents_removed": ([{**c, "attachments": [a for a in c["attachments"] if str(a).lower().endswith(image_ext)]}
                               for c in copy.deepcopy(claims)], False),
    }
    out = {}
    for mode, (cl, yolo) in modes.items():
        crashes: list[str] = []
        res, _ = run_set(cl, policies, base_dir, use_yolo=yolo, crashes=crashes)
        out[mode] = {
            "routes": dict(Counter(r.decision.route for r in res)),
            "decisions": dict(Counter(r.decision.decision for r in res)),
            "crashes": len(crashes), "crash_details": crashes,
            "covered_automatically": sum(r.decision.decision == "covered" for r in res),
        }
    return out


def to_markdown(m: dict[str, Any]) -> str:
    def f(x: Any) -> str:
        if x is None:
            return "n/a"
        return f"{x * 100:.1f} %" if isinstance(x, float) and x <= 1 else str(x)

    lines = [f"# VeriClaim metrics: `{m['set']}` set ({m['n_claims']} claims)", "",
             "| Metric | Value |", "|---|---|"]
    for key, label in [("decision_accuracy", "Decision accuracy"), ("route_accuracy", "Route accuracy"),
                       ("decision_and_route_accuracy", "Decision + route both correct"),
                       ("fraud_risk_label_accuracy", "Fraud-risk label accuracy"),
                       ("required_citations_present", "Required clauses cited"),
                       ("decisions_without_valid_citation", "Decisions without a valid citation (target 0)"),
                       ("payout_exact_match", "Payout exact match"),
                       ("automatic_rate", "Automatic rate"), ("human_review_rate", "Human-review rate"),
                       ("fraud_review_rate", "Fraud-review rate")]:
        lines.append(f"| {label} | {f(m[key])} |")
    fr = m["fraud"]
    lines += [f"| Fraud precision / recall / F1 | {f(fr['precision'])} / {f(fr['recall'])} / {f(fr['f1'])} |",
              f"| Fraud review threshold | {fr['threshold']} |",
              f"| Schema errors | {m['schema_errors']} |",
              f"| Latency mean / p95 per claim | {m['latency_ms']['mean']} ms / {m['latency_ms']['p95']} ms |",
              f"| Cost per claim | {m['cost_per_claim_eur']} EUR ({m['cost_note']}) |", ""]
    lines += ["## Route confusion matrix (rows = expected, columns = predicted)", "",
              "| expected \\ predicted | " + " | ".join(ROUTES) + " |", "|---|" + "---|" * len(ROUTES)]
    for a in ROUTES:
        lines.append(f"| {a} | " + " | ".join(str(m["route_confusion_matrix"][a][p]) for p in ROUTES) + " |")
    lines += ["", "## Fraud confusion matrix", "", "| | flagged | not flagged |", "|---|---|---|",
              f"| actual fraud | {fr['tp']} | {fr['fn']} |", f"| actual not fraud | {fr['fp']} | {fr['tn']} |", ""]
    lines += ["## Extraction exact match", "", "| Field | Correct / total |", "|---|---|"]
    for k, v in m["extraction_exact_match"].items():
        lines.append(f"| {k} | {v['correct']} / {v['total']} |")
    lines += ["", "## Per claim", "", "| Claim | Expected | Got | Score | Amount (got / expected) | OK |",
              "|---|---|---|---|---|---|"]
    for r in m["per_claim"]:
        lines.append(f"| {r['claim_id']} | {r['expected']} | {r['got']} | {r['fraud_score']:.2f} | "
                     f"{r['eligible_amount_eur']} / {r['expected_amount_eur']} | {'yes' if r['ok'] else '**no**'} |")
    if "degraded_modes" in m:
        lines += ["", "## Degraded modes (input or model unavailable)", "",
                  "| Mode | Routes | Covered automatically | Crashes |", "|---|---|---|---|"]
        for mode, v in m["degraded_modes"].items():
            lines.append(f"| {mode} | {v['routes']} | {v['covered_automatically']} | {v['crashes']} |")
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("set", choices=list(SETS))
    ap.add_argument("--no-yolo", action="store_true")
    ap.add_argument("--out", type=Path, default=config.RESULTS_DIR)
    args = ap.parse_args()
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    s = SETS[args.set]
    if args.set == "heldout":
        sheet = config.DATA_DIR / "heldout" / "descriptions.csv"
        with open(sheet, encoding="utf-8-sig", newline="") as fh:
            empty = [r["scenario_id"] for r in csv.DictReader(fh) if not (r.get("description") or "").strip()]
        if empty or not s["claims"].is_file():
            print(f"Held-out set not ready: {len(empty)} description(s) empty. "
                  "Fill data/heldout/descriptions.csv, then run scripts/build_heldout.py build.")
            return 2

    claims = load_claims(s["claims"])
    expected = {e["claim_id"]: e for e in load_json(s["expected"])}
    if args.set == "dev" and "CLM-SYN-001" in expected:
        expected["CLM-SYN-001"].setdefault("eligible_amount_eur", 1550.0)  # RESULTS_EXPECTATIONS.md example
    results, wall = run_set(claims, s["policies"], s["claims"].parent, use_yolo=not args.no_yolo)
    metrics = compute(args.set, results, wall, expected)
    metrics["vision_model"] = "disabled" if args.no_yolo else "enabled if available"
    metrics["degraded_modes"] = degraded(claims, s["policies"], s["claims"].parent)

    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / f"metrics-{args.set}.json").write_text(json.dumps(metrics, indent=2, ensure_ascii=False), encoding="utf-8")
    (args.out / f"metrics-{args.set}.md").write_text(to_markdown(metrics), encoding="utf-8")
    print(to_markdown(metrics))
    return 0


if __name__ == "__main__":
    sys.exit(main())
