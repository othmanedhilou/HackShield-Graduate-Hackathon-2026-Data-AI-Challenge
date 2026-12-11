"""Draft letter to the policyholder, built from the decision and the EvidenceStore only.

Why a template and not an LLM:
- the letter must never say something the decision does not support;
- every clause it mentions must be one the decision really cites;
- it must never accuse the customer of fraud (clause C-04: a signal is not proof).

A fixed template gives all three for free and is easy to audit. The letter is
still checked like an LLM output would be: ``validate_letter`` extracts every
clause id from the text and rejects any that the decision does not cite or the
store does not contain. If the check fails, a minimal neutral letter is used
instead and the problem is reported (this is where an optional LLM draft would
be regenerated). The letter is a draft for the claims handler, never sent
automatically.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Optional

from .citations import invalid_citations
from .models import Decision, EvidenceStore

_CLAUSE_RX = re.compile(r"\bC-\d+\b")
# Words that would sound like an accusation; a letter must never contain them.
_FORBIDDEN = ("fraude", "fraudul", "frauduleux", "mensonge", "falsifi", "escroquer")

_TYPE_FR = {"collision": "collision", "mechanical_failure": "panne mécanique", "theft": "vol",
            "glass": "bris de glace"}
_GAP_FR = {"devis de reparation absent ou illisible": "un devis de réparation lisible",
           "aucune photo exploitable": "des photos nettes des dommages"}


@dataclass
class Letter:
    text: str
    citations: list[str]
    valid: bool
    problems: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"text": self.text, "citations": self.citations, "valid": self.valid, "problems": self.problems}


def _join(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " et " + items[-1]


def _eur(v: Optional[float]) -> str:
    if v is None:
        return "-"
    s = f"{v:,.2f}".replace(",", " ").replace(".", ",")
    return (s[:-3] if s.endswith(",00") else s) + " €"


def _attr(store: EvidenceStore, evidence_id: str, key: str) -> Any:
    return store.attr(evidence_id, key)


def _fr_date(iso: Optional[str]) -> str:
    if not iso or len(iso) != 10:
        return iso or "la date déclarée"
    y, m, d = iso.split("-")
    return f"{d}/{m}/{y}"


def _body(decision: Decision, store: EvidenceStore) -> str:
    date = _fr_date(_attr(store, "ev-form-incident-date", "incident_date"))
    kind = _TYPE_FR.get(_attr(store, "ev-form-incident-type", "declared_type") or "", "sinistre")
    claimed = _attr(store, "ev-form-claim-amount", "amount_eur")
    quote = _attr(store, "ev-pdf-estimate-amount", "amount_eur")
    deductible = _attr(store, "ev-policy-deductible", "deductible_eur")
    clauses = [c for c in decision.citations if c.startswith("C-")]
    rule = (decision.reasons[0] if decision.reasons else "")
    intro = f"Nous avons bien reçu votre déclaration de sinistre ({kind}) du {date}, dossier {decision.claim_id}."

    if decision.decision == "covered" and decision.route == "automatic":
        base = min(claimed, quote) if claimed is not None and quote is not None else quote
        lines = [intro,
                 "Après examen des pièces transmises, votre sinistre est pris en charge.",
                 f"Montant retenu : {_eur(base)}, moins la franchise de votre contrat ({_eur(deductible)}), "
                 f"soit une indemnité de {_eur(decision.eligible_amount_eur)}."]
        if claimed is not None and quote is not None and claimed < quote:
            lines.append("Ce montant correspond à la somme que vous avez demandée, inférieure au devis.")
        if clauses:
            lines.append(f"Cette décision s'appuie sur les clauses {_join(clauses)} de votre contrat.")
        lines.append("Le règlement sera effectué après validation par votre gestionnaire.")
        return "\n\n".join(lines)

    if decision.decision == "not_covered":
        if rule.startswith("rule 2"):
            why = "la date du sinistre se situe en dehors de la période de validité de votre contrat"
        elif "excluded by clause" in rule:
            why = f"ce type d'événement ({kind}) est exclu par votre contrat"
        else:
            why = f"la garantie correspondant à ce type d'événement ({kind}) ne figure pas dans votre contrat"
        lines = [intro, f"Nous regrettons de vous informer que ce sinistre ne peut pas être pris en charge : {why}."]
        if clauses:
            lines.append(f"Référence : clause{'s' if len(clauses) > 1 else ''} {_join(clauses)} de votre contrat.")
        lines.append("Si vous disposez d'éléments complémentaires, vous pouvez nous les transmettre : "
                     "votre dossier sera réexaminé.")
        return "\n\n".join(lines)

    if decision.route == "fraud_review":
        # Neutral on purpose: the customer is never told that a fraud signal fired.
        return "\n\n".join([
            intro,
            "Votre dossier fait l'objet d'une vérification complémentaire par nos services, "
            "comme le prévoit votre contrat pour certains dossiers.",
            "Cette étape est habituelle et ne préjuge pas de la décision finale. "
            "Un gestionnaire pourra vous contacter pour obtenir des précisions.",
        ])

    # human review: say what is missing when we know it
    gaps = []
    if rule.startswith("rule 6:"):
        for part in rule.split(":", 2)[-1].split(";"):
            gaps.append(_GAP_FR.get(part.strip(), part.strip()))
    lines = [intro, "Votre dossier va être examiné par un gestionnaire avant toute décision."]
    if gaps:
        lines.append("Pour accélérer son traitement, merci de nous transmettre : " + ", ".join(gaps) + ".")
    if clauses:
        lines.append(f"Référence : clause{'s' if len(clauses) > 1 else ''} {_join(clauses)} de votre contrat.")
    lines.append("Aucune décision n'a encore été prise sur la prise en charge.")
    return "\n\n".join(lines)


def _wrap(body: str) -> str:
    return ("Madame, Monsieur,\n\n" + body +
            "\n\nNous vous prions d'agréer, Madame, Monsieur, nos salutations distinguées.\n\n"
            "Le service sinistres\n\n"
            "[Brouillon généré par VeriClaim, à valider par un gestionnaire avant envoi.]")


def validate_letter(text: str, decision: Decision, store: EvidenceStore) -> list[str]:
    """Problems in a letter: clauses not cited by the decision or absent from the store, accusing words."""
    problems = []
    cited = set(decision.citations)
    for c in sorted(set(_CLAUSE_RX.findall(text))):
        if c not in cited:
            problems.append(f"{c} mentioned but not cited by the decision")
        elif invalid_citations([c], store):
            problems.append(f"{c} not found in the evidence store")
    low = text.lower()
    problems += [f"accusing word: {w}" for w in _FORBIDDEN if w in low]
    return problems


def draft_letter(decision: Decision, store: EvidenceStore) -> Letter:
    text = _wrap(_body(decision, store))
    problems = validate_letter(text, decision, store)
    if problems:  # fall back to a letter that cites nothing and promises nothing
        text = _wrap(f"Nous avons bien reçu votre déclaration (dossier {decision.claim_id}). "
                     "Votre dossier est en cours d'examen par un gestionnaire, qui reviendra vers vous.")
        return Letter(text=text, citations=[], valid=False, problems=problems)
    return Letter(text=text, citations=sorted(set(_CLAUSE_RX.findall(text))), valid=True)
