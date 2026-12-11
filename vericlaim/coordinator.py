"""Coordinator: runs every step in a fixed order, times it, never stops on errors.

Order (same for every claim, so results are reproducible):

1. validation       ingest.build_bundle            -> invalid_input / low_quality
2. classification   agents.classify                -> domain + type check
3. specialists      form, document, image, contract agents, run in parallel
4. history          duplicate-photo check against earlier claims
5. schema           EvidenceStore validated against the official JSON schema
6. consistency      cross-document checks
7. fraud            weighted signals -> score
8. arbiter          blind decision from a serialised copy of the store
9. citations        every citation must exist, else citation_invalid + human review

If a step crashes, the error is recorded as ``extraction_failed`` for that
step and the pipeline continues: a claim always gets a decision.
"""

from __future__ import annotations

import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

import imagehash
import jsonschema

from . import arbiter, citations, config, consistency, fraud
from .agents import classify, contract_agent, document_agent, form_agent, image_agent
from .ingest import build_bundle, load_claims, load_contract, load_policies
from .models import Decision, Evidence, EvidenceStore


class ClaimHistory:
    """Photos seen in earlier claims (processing order). Used for duplicate detection."""

    def __init__(self) -> None:
        self._seen: list[tuple[str, str, str]] = []  # (claim_id, hash_type, hash)

    def find(self, ev: Evidence, claim_id: str) -> Optional[str]:
        htype, h = ev.attributes.get("hash_type"), ev.attributes.get("hash")
        if not h:
            return None
        for other_id, other_type, other_hash in self._seen:
            if other_id == claim_id or other_type != htype:
                continue
            if htype == "phash":
                dist = imagehash.hex_to_hash(h) - imagehash.hex_to_hash(other_hash)
                if dist <= config.DUPLICATE_PHASH_DISTANCE:
                    return other_id
            elif h == other_hash:
                return other_id
        return None

    def register(self, claim_id: str, evidences: list[Evidence]) -> None:
        for ev in evidences:
            if ev.source_type == "image" and ev.attributes.get("hash"):
                self._seen.append((claim_id, ev.attributes["hash_type"], ev.attributes["hash"]))


@dataclass
class ClaimResult:
    claim_id: str
    store: EvidenceStore
    decision: Decision
    schema_errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"decision": self.decision.model_dump(mode="json"), "evidence_store": self.store.schema_dict()}


class Pipeline:
    def __init__(self, policies: dict[str, dict], clauses: list[dict[str, str]], base_dir: Path,
                 use_yolo: bool = True, schema_path: Path = config.SCHEMA_PATH):
        if not use_yolo:
            os.environ["VERICLAIM_YOLO"] = "0"
        self.policies = policies
        self.base_dir = Path(base_dir)
        self.index = contract_agent.ContractIndex(clauses)
        self.history = ClaimHistory()
        self.schema = json.loads(Path(schema_path).read_text(encoding="utf-8")) if Path(schema_path).is_file() else None

    @classmethod
    def from_files(cls, claims_path: Path = config.DEFAULT_CLAIMS, policies_path: Path = config.DEFAULT_POLICIES,
                   contract_path: Path = config.DEFAULT_CONTRACT, use_yolo: bool = True) -> tuple["Pipeline", list[dict]]:
        pipe = cls(load_policies(policies_path), load_contract(contract_path), Path(claims_path).parent, use_yolo)
        return pipe, load_claims(claims_path)

    def run_claim(self, raw: dict[str, Any]) -> ClaimResult:
        timings: dict[str, float] = {}

        def timed(name: str, fn: Callable[[], Any], store: Optional[EvidenceStore] = None) -> Any:
            t0 = time.perf_counter()
            try:
                return fn()
            except Exception as exc:  # never stop the pipeline
                if store is not None:
                    store.add_error("extraction_failed", name, f"{exc.__class__.__name__}: {exc}")
                return None
            finally:
                timings[name] = round((time.perf_counter() - t0) * 1000, 1)

        # 1. validation
        t0 = time.perf_counter()
        bundle = build_bundle(raw, self.policies, self.base_dir)
        timings["validation"] = round((time.perf_counter() - t0) * 1000, 1)
        store = EvidenceStore(claim_id=bundle.claim_id)
        for state, message in bundle.errors:
            store.add_error(state, "validation", message)

        # 2. classification
        for ev in timed("classification", lambda: classify.run(bundle), store) or []:
            store.add(ev)

        # 3. specialists in parallel (results added in a fixed order)
        def run_specialist(name: str, fn: Callable[[], Any]) -> tuple[str, Any, Optional[str], float]:
            s0 = time.perf_counter()
            try:
                return name, fn(), None, (time.perf_counter() - s0) * 1000
            except Exception as exc:
                return name, None, f"{exc.__class__.__name__}: {exc}", (time.perf_counter() - s0) * 1000

        jobs = {
            "form_agent": lambda: (form_agent.run(bundle), []),
            "document_agent": lambda: document_agent.run(bundle.documents()),
            "image_agent": lambda: image_agent.run(bundle.images()),
            "contract_agent": lambda: (contract_agent.run(self.index, bundle.incident_type), []),
        }
        with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
            futures = [pool.submit(run_specialist, n, f) for n, f in jobs.items()]
            outcomes = [f.result() for f in futures]
        for name, result, err, ms in outcomes:
            timings[name] = round(ms, 1)
            if err:
                store.add_error("extraction_failed", name, err)
                continue
            evidences, errors = result
            for ev in evidences:
                store.add(ev)
            for state, message, ev_id in errors:
                store.add_error(state, name, message, [ev_id] if ev_id else None)

        # 4. history: same photo already used in an earlier claim?
        def history_check() -> None:
            for ev in store.evidences:
                if ev.source_type == "image":
                    other = self.history.find(ev, store.claim_id)
                    if other:
                        ev.attributes["duplicate_of"] = other
        timed("history", history_check, store)

        # 5. schema validation (official JSON schema)
        schema_errors: list[str] = []
        if self.schema:
            validator = jsonschema.Draft202012Validator(self.schema)
            schema_errors = [f"{'/'.join(map(str, e.path))}: {e.message}" for e in validator.iter_errors(store.schema_dict())]
            for msg in schema_errors:
                store.add_error("extraction_failed", "schema", msg)

        # 6-7. consistency, then fraud (fraud uses the consistency findings)
        report = timed("consistency", lambda: consistency.assess(store), store)
        if report is not None:
            store.consistency = report
        assessment = timed("fraud", lambda: fraud.assess(store), store)
        if assessment is not None:
            store.fraud = assessment

        # 8. blind arbiter: it only gets a serialised copy of the store
        blind_copy = EvidenceStore.model_validate_json(store.model_dump_json())
        decision = timed("arbiter", lambda: arbiter.decide(blind_copy), store)
        if decision is None:
            decision = Decision(claim_id=store.claim_id, decision="undetermined", route="human_review",
                                fraud_score=store.fraud.score, fraud_risk=store.fraud.risk,
                                confidence=0.0, needs_human_review=True,
                                explanation="Erreur interne de l'arbitre : revue humaine requise.")

        # 9. citation check
        decision = timed("citations", lambda: citations.enforce(decision, store), store) or decision

        if decision.route != "automatic":
            store.add_error("needs_human_review", "routing", f"route = {decision.route}")
        decision = decision.model_copy(update={"error_states": store.error_states(), "timings_ms": timings})

        self.history.register(store.claim_id, store.evidences)
        return ClaimResult(claim_id=store.claim_id, store=store, decision=decision, schema_errors=schema_errors)

    def run_all(self, claims: list[dict[str, Any]]) -> list[ClaimResult]:
        return [self.run_claim(c) for c in claims]
