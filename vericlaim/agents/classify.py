"""Classification step: domain + checking the declared incident type.

The form already gives a type ("collision", "mechanical_failure"...). We do
not force a type: we *check* the declared one against the description.

Outcomes (attribute ``status``):
- ``agree``        description keywords point to the declared type;
- ``unverified``   description has no type keyword: we keep the declared type;
- ``contradict``   description points to another type -> human review;
- ``out_of_scope`` description mentions an event the contract does not handle
                   (fire, flood, hail, vandalism) -> human review;
- ``unknown``      declared type is not one we know -> human review.

Keyword rules are used instead of an AI classifier on purpose: they are
explainable ("matched 'panne' -> mechanical_failure"), deterministic, and work
on Darija/French mixes that most pretrained classifiers handle poorly.
"""

from __future__ import annotations

from ..ingest import ClaimBundle
from ..lexicon import INCIDENT_TYPES, NEGATION_PATTERNS, OUT_OF_SCOPE_EVENTS, VAGUE_MARKERS
from ..models import Evidence
from ..text_norm import find_keywords, flatten, normalize, strip_patterns


def run(bundle: ClaimBundle) -> list[Evidence]:
    text = normalize(bundle.description)
    cleaned, negations = strip_patterns(text, NEGATION_PATTERNS)

    hits = {t: find_keywords(cleaned, flatten(words)) for t, words in INCIDENT_TYPES.items()}
    hits = {t: k for t, k in hits.items() if k}
    out_of_scope = {e: k for e, words in OUT_OF_SCOPE_EVENTS.items()
                    if (k := find_keywords(cleaned, flatten(words)))}
    vague = find_keywords(text, flatten(VAGUE_MARKERS))

    declared = bundle.incident_type
    detected = max(hits, key=lambda t: len(hits[t])) if hits else None
    total_hits = sum(len(v) for v in hits.values())

    if declared not in INCIDENT_TYPES:
        status, confidence = "unknown", 0.3
    elif out_of_scope:
        status, confidence = "out_of_scope", 0.8
    elif not hits:
        status, confidence = "unverified", 0.6
    elif declared in hits and detected == declared:
        status = "agree"
        confidence = round(min(0.99, 0.7 + 0.3 * len(hits[declared]) / total_hits), 2)
    elif declared in hits:
        # declared type mentioned, but another type mentioned more: mixed story
        status, confidence = "contradict", 0.6
    else:
        status, confidence = "contradict", round(min(0.95, 0.6 + 0.1 * len(hits[detected])), 2)

    effective = declared if status in ("agree", "unverified") else None
    labels = {
        "agree": f"La description confirme le type declare '{declared}'.",
        "unverified": f"La description ne contient aucun indice de type ; le type declare '{declared}' est conserve.",
        "contradict": f"La description evoque '{detected}' alors que le type declare est '{declared}'.",
        "out_of_scope": f"La description evoque un evenement non traite par le contrat ({', '.join(out_of_scope)}).",
        "unknown": f"Le type declare '{declared}' n'est pas reconnu.",
    }
    return [Evidence(
        evidence_id="ev-classify-incident-type", source_type="form",
        source_ref="claim#/incident/description",
        claim=labels[status], confidence=confidence,
        attributes={
            "domain": "auto", "declared_type": declared, "detected_type": detected,
            "effective_type": effective, "status": status, "matched_keywords": hits,
            "negations_removed": negations, "out_of_scope_events": out_of_scope,
            "vague_markers": vague, "method": "keyword-rules",
        },
    )]
