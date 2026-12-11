"""Citation validator: rejects any citation that does not exist in the store.

Valid citations:
- ``ev-...``  an evidence id present in the EvidenceStore;
- ``C-..``    a clause id that the contract agent retrieved into the store.

Anything else (a typo, an invented id, a clause that was never retrieved) is
invalid. The coordinator then records ``citation_invalid``, removes the bad
citations and forces a human review: a decision is never shown with an
unverifiable citation. The arbiter is deterministic, so "regenerating" it
would give the same answer; regeneration applies to the optional LLM letter.
"""

from __future__ import annotations

from .models import Decision, EvidenceStore


def invalid_citations(citations: list[str], store: EvidenceStore) -> list[str]:
    ids = store.ids()
    clauses = store.clause_ids()
    bad = []
    for c in citations:
        if c.startswith("ev-"):
            ok = c in ids
        elif c.startswith("C-"):
            ok = c in clauses
        else:
            ok = False
        if not ok:
            bad.append(c)
    return bad


def check_decision(decision: Decision, store: EvidenceStore) -> list[str]:
    """All invalid references in a decision: citations and fraud-signal evidence ids."""
    bad = invalid_citations(decision.citations, store)
    for sig in store.fraud.details:
        bad += [i for i in invalid_citations(sig.evidence_ids, store) if i not in bad]
    if not decision.citations:
        bad.append("<no citation>")
    return bad


def enforce(decision: Decision, store: EvidenceStore) -> Decision:
    """Validate; on failure record citation_invalid and route to a human."""
    bad = check_decision(decision, store)
    if not bad:
        return decision
    store.add_error("citation_invalid", "citations", f"invalid citations rejected: {', '.join(bad)}")
    kept = [c for c in decision.citations if c not in bad]
    return decision.model_copy(update={
        "citations": kept,
        "decision": "undetermined" if decision.decision == "covered" else decision.decision,
        "route": "human_review" if decision.route == "automatic" else decision.route,
        "eligible_amount_eur": None if decision.decision == "covered" else decision.eligible_amount_eur,
        "needs_human_review": True,
        "error_states": store.error_states(),
        "reasons": decision.reasons + [f"citation check: rejected {', '.join(bad)}"],
        "explanation": decision.explanation + " [Citation(s) invalide(s) rejetee(s) : revue humaine.]",
    })
