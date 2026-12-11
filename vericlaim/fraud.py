"""Fraud score: weighted, explainable rules.

score = sum of the weights of the signals that fire, capped at 1.0.
Each fired signal is listed with its reason and the evidence ids behind it.

A signal is not proof (clause C-04): a high score only sends the claim to
the fraud team; the system never accuses anyone.

Risk level:
- ``high``    score >= FRAUD_REVIEW_THRESHOLD (0.5) -> fraud_review
- ``medium``  score >= 0.3 (recorded, no route change on its own)
- ``low``     otherwise
- ``unknown`` no repair quote was provided, so the main checks (quote date,
              amount) could not run, and nothing else fired.
"""

from __future__ import annotations

from datetime import date
from typing import Optional

from . import config
from .consistency import primary_quote
from .models import EvidenceStore, FraudAssessment, FraudSignal

W = config.FRAUD_WEIGHTS


def _d(value: Optional[str]) -> Optional[date]:
    try:
        return date.fromisoformat(value[:10]) if value else None
    except ValueError:
        return None


def assess(store: EvidenceStore) -> FraudAssessment:
    signals: list[FraudSignal] = []
    rep = store.consistency

    for code in ("quote_before_incident", "claimed_far_above_quote", "quote_zone_mismatch",
                 "photo_taken_before_incident"):
        for issue in [i for i in rep.details if i.code == code]:
            signals.append(FraudSignal(code=code, weight=W[code], reason=issue.message,
                                       evidence_ids=issue.evidence_ids))

    dups = [e for e in store.evidences if e.source_type == "image" and e.attributes.get("duplicate_of")]
    if dups:
        others = sorted({e.attributes["duplicate_of"] for e in dups})
        signals.append(FraudSignal(
            code="duplicate_photo", weight=W["duplicate_photo"],
            reason=f"Photo(s) deja utilisee(s) dans un dossier anterieur : {', '.join(others)}.",
            evidence_ids=[e.evidence_id for e in dups]))

    vague = store.attr("ev-classify-incident-type", "vague_markers") or []
    if vague:
        signals.append(FraudSignal(
            code="vague_description", weight=W["vague_description"],
            reason=f"Description vague ou hesitante ({', '.join(v.rstrip('*') for v in vague)}).",
            evidence_ids=["ev-classify-incident-type", "ev-form-description"]))

    start = _d(store.attr("ev-policy-period", "effective_from"))
    incident = _d(store.attr("ev-form-incident-date", "incident_date"))
    if start and incident and 0 <= (incident - start).days < config.RECENT_POLICY_DAYS:
        signals.append(FraudSignal(
            code="recent_policy", weight=W["recent_policy"],
            reason=f"Sinistre {(incident - start).days} jours apres le debut de la police.",
            evidence_ids=["ev-policy-period", "ev-form-incident-date"]))

    score = round(min(1.0, sum(s.weight for s in signals)), 3)
    has_quote = primary_quote(store)["amount"] is not None
    if score >= config.FRAUD_REVIEW_THRESHOLD:
        risk = "high"
    elif score >= config.FRAUD_MEDIUM_THRESHOLD:
        risk = "medium"
    elif not has_quote and not store.by_prefix("ev-pdf-estimate"):
        risk = "unknown"
    else:
        risk = "low"

    return FraudAssessment(
        score=score, risk=risk, threshold=config.FRAUD_REVIEW_THRESHOLD, details=signals,
        signals=[f"{s.code} (+{s.weight:.2f}): {s.reason}" for s in signals],
    )
