"""Blind arbiter: decides from the validated EvidenceStore only.

It receives an ``EvidenceStore`` object and nothing else: no file paths, no
raw claim, no access to the contract file. Clauses can be cited only if the
contract agent retrieved them into the store. A test deletes the raw files
and checks that the same decision comes out.

Rules, applied in this order (the first rule that applies decides):

1. Invalid input             -> undetermined / human_review      (C-03)
2. Incident outside policy   -> not_covered  / automatic         (coverage clause, C-01)
3. Contract exclusion, or
   event type not in policy  -> not_covered  / automatic         (C-02 / C-01)
4. Fraud score >= threshold  -> undetermined / fraud_review      (C-01 + C-04)
5. Type unclear / no clause  -> undetermined / human_review      (C-03)
6. Missing or unusable proof -> undetermined / human_review      (C-03)
7. Contradiction / low conf. -> undetermined / human_review      (C-01: damage must be consistent)
8. Otherwise                 -> covered      / automatic, pay quote - deductible (C-01 + C-05)

Why exclusions (3) come before fraud (4): when the contract clearly excludes
the claim, nothing is paid, so there is nothing for a fraud review to
protect; the signals stay recorded in the store for the claim history.
"""

from __future__ import annotations

from datetime import date
from typing import Optional

from . import config
from .consistency import effective_type, primary_quote, quote_relevance
from .models import Decision, Evidence, EvidenceStore

COVERAGE_KEY = {"collision": "collision_damage", "theft": "theft", "glass": "glass"}


def _d(value: Optional[str]) -> Optional[date]:
    try:
        return date.fromisoformat(value[:10]) if value else None
    except ValueError:
        return None


def _cid(ev: Optional[Evidence]) -> list[str]:
    return [ev.attributes["clause_id"]] if ev is not None else []


def _existing(store: EvidenceStore, ids: list[str]) -> list[str]:
    out: list[str] = []
    for i in ids:
        if i and i not in out and (i.startswith("C-") or store.get(i) is not None):
            out.append(i)
    return out


def _confidence(store: EvidenceStore, citations: list[str]) -> float:
    confs = [store.get(c).confidence for c in citations if c.startswith("ev-") and store.get(c)]
    return round(min(confs), 3) if confs else 0.5


def decide(store: EvidenceStore) -> Decision:
    reasons: list[str] = []
    fraud = store.fraud
    cov = store.clause_for_topic("coverage")
    exc = store.clause_for_topic("exclusion")
    evi = store.clause_for_topic("evidence")
    frc = store.clause_for_topic("fraud")
    ded = store.clause_for_topic("deductible")
    etype = effective_type(store)
    declared = store.attr("ev-form-incident-type", "declared_type")
    cov_fits = cov is not None and bool(cov.attributes.get("mentions_type")) and \
        declared is not None and etype == declared

    def make(decision: str, route: str, cites: list[str], explanation: str,
             amount: Optional[float] = None) -> Decision:
        cites = _existing(store, cites)
        return Decision(
            claim_id=store.claim_id, decision=decision, route=route,
            fraud_score=fraud.score, fraud_risk=fraud.risk, fraud_signals=list(fraud.signals),
            eligible_amount_eur=amount, citations=cites, confidence=_confidence(store, cites),
            needs_human_review=route != "automatic", explanation=explanation, reasons=reasons,
            error_states=store.error_states(),
        )

    # 1. Invalid input --------------------------------------------------------
    required = ["ev-form-incident-date", "ev-form-incident-type", "ev-form-claim-amount", "ev-policy-period"]
    missing = [r for r in required if store.get(r) is None]
    if missing or any(e.state == "invalid_input" and "policy" in e.message for e in store.errors):
        reasons.append(f"rule 1: invalid input (missing: {', '.join(missing) or 'policy'})")
        return make("undetermined", "human_review", _cid(evi) + ["ev-form-attachments"] + required,
                    "Dossier incomplet ou invalide : une information obligatoire manque. "
                    "Revue humaine requise avant toute decision.")

    # 2. Incident date outside the policy period -----------------------------
    incident = _d(store.attr("ev-form-incident-date", "incident_date"))
    start = _d(store.attr("ev-policy-period", "effective_from"))
    end = _d(store.attr("ev-policy-period", "effective_to"))
    if incident and ((start and incident < start) or (end and incident > end)):
        reasons.append("rule 2: incident outside the policy effective dates")
        return make("not_covered", "automatic",
                    (_cid(cov) if cov_fits else []) + ["ev-form-incident-date", "ev-policy-period"],
                    f"Sinistre du {incident} hors de la periode de validite de la police "
                    f"({start} au {end}). Non couvert.")

    # 3. Clear contract exclusion / event not insured by this policy ---------
    if etype and exc is not None and exc.attributes.get("excludes_type"):
        reasons.append(f"rule 3: '{etype}' is excluded by clause {exc.attributes['clause_id']}")
        return make("not_covered", "automatic",
                    _cid(exc) + ["ev-form-incident-type", "ev-classify-incident-type", "ev-policy-coverage"],
                    f"Le sinistre declare ({etype.replace('_', ' ')}) est exclu par la clause "
                    f"{exc.attributes['clause_id']}. Non couvert.")
    coverage = store.attr("ev-policy-coverage", "coverage", []) or []
    key = COVERAGE_KEY.get(etype or "")
    if key and key not in coverage:
        reasons.append(f"rule 3: guarantee '{key}' not in the policy")
        return make("not_covered", "automatic",
                    (_cid(cov) if cov_fits else []) + ["ev-policy-coverage", "ev-form-incident-type",
                                                       "ev-classify-incident-type"],
                    f"La police ne comprend pas la garantie '{key}' (garanties : "
                    f"{', '.join(coverage) or 'aucune'}). Non couvert.")

    # 4. Fraud review -----------------------------------------------------------
    if fraud.score >= fraud.threshold:
        sig_ids = [i for s in fraud.details for i in s.evidence_ids]
        reasons.append(f"rule 4: fraud score {fraud.score:.2f} >= {fraud.threshold}")
        return make("undetermined", "fraud_review", (_cid(cov) if cov_fits else []) + _cid(frc) + sig_ids,
                    f"Plusieurs incoherences relevees (score {fraud.score:.2f}). Le dossier est transmis "
                    "a l'equipe fraude pour verification ; un signal n'est pas une preuve de fraude.")

    # 5. Type unclear, or no clause clearly covers this event ----------------
    status = store.attr("ev-classify-incident-type", "status")
    if status in ("contradict", "out_of_scope", "unknown") or not cov_fits:
        why = {"contradict": "la description contredit le type declare",
               "out_of_scope": "l'evenement decrit n'est pas traite par le contrat",
               "unknown": "le type declare n'est pas reconnu"}.get(status, "aucune clause ne couvre clairement ce type de sinistre")
        reasons.append(f"rule 5: {why}")
        return make("undetermined", "human_review",
                    _cid(evi) + ["ev-classify-incident-type", "ev-form-incident-type", "ev-policy-coverage"],
                    f"Decision impossible automatiquement : {why}. Revue humaine requise.")

    # 6. Completeness: quote and usable photos (C-03) -------------------------
    q = primary_quote(store)
    relevant = quote_relevance(store)
    images = [e for e in store.evidences if e.source_type == "image"]
    usable_images = [e for e in images if e.confidence >= config.MIN_IMAGE_CONFIDENCE
                     and e.attributes.get("severity") not in (None, "unknown")]
    gaps = []
    if q["amount"] is None:
        gaps.append("devis de reparation absent ou illisible")
    elif relevant is False:
        gaps.append("devis sans rapport avec le sinistre declare")
    if not usable_images:
        gaps.append("aucune photo exploitable")
    blocking_errors = [e for e in store.errors if e.state in ("low_quality", "extraction_failed", "invalid_input")]
    if blocking_errors and not gaps:
        gaps.append("piece jointe inutilisable (" + "; ".join(e.message for e in blocking_errors[:2]) + ")")
    if gaps:
        reasons.append("rule 6: incomplete evidence: " + "; ".join(gaps))
        issue_ids = [i for d in store.consistency.details if d.severity != "info" for i in d.evidence_ids]
        return make("undetermined", "human_review",
                    _cid(evi) + ["ev-form-attachments"] + [e.evidence_id for e in images] + issue_ids,
                    "Preuves insuffisantes : " + "; ".join(gaps) + ". Un element manquant n'est pas "
                    "une preuve de fraude ; revue humaine requise. Aucun montant n'est estime.")

    # 7. Contradictions or weak confidence (C-01: damage must be consistent) --
    blocking = [d for d in store.consistency.details if d.severity in ("soft", "hard")]
    weak_amount = q["amount"].confidence < config.MIN_AMOUNT_CONFIDENCE
    if blocking or weak_amount:
        msgs = [d.message for d in blocking] + (["montant du devis extrait avec une confiance faible"] if weak_amount else [])
        reasons.append("rule 7: " + " | ".join(d.code for d in blocking) + (" weak_amount" if weak_amount else ""))
        ids = [i for d in blocking for i in d.evidence_ids] + [q["amount"].evidence_id]
        return make("undetermined", "human_review", _cid(cov) + ids,
                    "Le dommage n'est pas clairement coherent avec le sinistre declare : "
                    + " ".join(msgs) + " Revue humaine requise.")

    # 8. Covered ------------------------------------------------------------------
    if ded is None:
        reasons.append("rule 8: deductible clause not retrieved, cannot compute the payout")
        return make("undetermined", "human_review", _cid(cov) + ["ev-policy-deductible"],
                    "Collision couverte mais la clause de franchise n'a pas ete retrouvee ; revue humaine.")
    claimed = float(store.attr("ev-form-claim-amount", "amount_eur"))
    quote_amount = float(q["amount"].attributes["amount_eur"])
    deductible = float(store.attr("ev-policy-deductible", "deductible_eur", 0.0))
    base = min(claimed, quote_amount)
    amount = round(max(0.0, base - deductible), 2)
    reasons.append(f"rule 8: covered, payout = min(claimed {claimed:g}, quote {quote_amount:g}) - deductible {deductible:g}")
    damage_imgs = [e.evidence_id for e in usable_images if e.attributes.get("damage_visible")]
    return make("covered", "automatic",
                ["ev-form-incident-date", "ev-policy-period", "ev-policy-coverage", "ev-classify-incident-type",
                 q["amount"].evidence_id, "ev-form-claim-amount", "ev-policy-deductible"] + damage_imgs
                + _cid(cov) + _cid(ded),
                f"{(etype or '').replace('_', ' ').capitalize()} couverte. Le montant eligible est le devis de "
                f"{base:g} EUR moins la franchise de {deductible:g} EUR, soit {amount:g} EUR.",
                amount=amount)
