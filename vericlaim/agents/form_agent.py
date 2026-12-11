"""Form agent: turns the claim form and the customer's policy into evidence.

Confidence 1.0 here means "read without ambiguity from a structured field",
not "true": a declared amount is still only what the customer says. The
other agents and the consistency check are there to verify it.
"""

from __future__ import annotations

from ..ingest import ClaimBundle
from ..models import Evidence
from ..zones import extract_areas


def run(bundle: ClaimBundle) -> list[Evidence]:
    out: list[Evidence] = []
    if bundle.incident_date:
        out.append(Evidence(
            evidence_id="ev-form-incident-date", source_type="form",
            source_ref="claim#/incident/date",
            claim=f"La date du sinistre declaree est le {bundle.incident_date.isoformat()}.",
            confidence=1.0, attributes={"incident_date": bundle.incident_date.isoformat()},
        ))
    if bundle.incident_type:
        out.append(Evidence(
            evidence_id="ev-form-incident-type", source_type="form",
            source_ref="claim#/incident/type",
            claim=f"Le type de sinistre declare est '{bundle.incident_type}'.",
            confidence=1.0, attributes={"declared_type": bundle.incident_type},
        ))
    if bundle.description:
        areas = sorted(extract_areas(bundle.description))
        out.append(Evidence(
            evidence_id="ev-form-description", source_type="form",
            source_ref="claim#/incident/description",
            claim=f"Description declaree : \"{bundle.description}\"",
            confidence=1.0, attributes={"text": bundle.description, "areas": areas},
        ))
    if bundle.amount_claimed is not None:
        out.append(Evidence(
            evidence_id="ev-form-claim-amount", source_type="form",
            source_ref="claim#/estimated_amount_eur",
            claim=f"Le montant reclame est de {bundle.amount_claimed:g} EUR.",
            confidence=1.0, attributes={"amount_eur": bundle.amount_claimed},
        ))

    photos = [a.name for a in bundle.attachments if a.kind == "image"]
    docs = [a.name for a in bundle.attachments if a.kind == "document"]
    out.append(Evidence(
        evidence_id="ev-form-attachments", source_type="form", source_ref="claim#/attachments",
        claim=f"Pieces jointes declarees : {len(photos)} image(s), {len(docs)} document(s).",
        confidence=1.0, attributes={"images": photos, "documents": docs},
    ))

    p = bundle.policy
    if p:
        ref = f"policies#{p['policy_id']}"
        out.append(Evidence(
            evidence_id="ev-policy-period", source_type="contract", source_ref=ref + "/effective",
            claim=f"La police {p['policy_id']} est valable du {p.get('effective_from')} au {p.get('effective_to')}.",
            confidence=1.0,
            attributes={"policy_id": p["policy_id"], "effective_from": p.get("effective_from"),
                        "effective_to": p.get("effective_to")},
        ))
        coverage = list(p.get("coverage") or [])
        out.append(Evidence(
            evidence_id="ev-policy-coverage", source_type="contract", source_ref=ref + "/coverage",
            claim=f"Garanties actives : {', '.join(coverage) or 'aucune'}.",
            confidence=1.0, attributes={"coverage": coverage, "product": p.get("product")},
        ))
        out.append(Evidence(
            evidence_id="ev-policy-deductible", source_type="contract", source_ref=ref + "/deductible_eur",
            claim=f"La franchise de la police est de {p.get('deductible_eur', 0):g} EUR.",
            confidence=1.0, attributes={"deductible_eur": float(p.get("deductible_eur") or 0)},
        ))
    return out
