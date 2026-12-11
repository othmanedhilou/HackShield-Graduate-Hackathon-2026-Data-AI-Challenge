"""Contract agent: finds the relevant clauses with BM25 search (retrieval).

Instead of a hard-coded table "collision -> C-01", the agent searches the
contract with one query per decision topic (coverage, exclusion, evidence,
fraud review, deductible) and stores the best-matching clause for each topic
as evidence. The arbiter can then only cite clauses that were retrieved and
stored: if the contract is renumbered or reworded, retrieval follows.

BM25 is a classic keyword-relevance score (used by search engines): it rewards
query words that are frequent in a clause and rare in the other clauses.
"""

from __future__ import annotations

import re
from typing import Optional

from rank_bm25 import BM25Okapi

from ..models import Evidence
from ..text_norm import normalize

_STOPWORDS = {
    "the", "a", "an", "is", "are", "of", "and", "or", "to", "by", "in", "on", "when", "it", "be",
    "not", "itself", "from", "with", "without", "between", "this", "that", "stated", "for",
}

TOPIC_QUERIES: dict[str, str] = {
    "coverage": "{type} damage covered incident effective dates",
    "exclusion": "{type} excluded",
    "evidence": "claimant provide description reasonable evidence damage missing evidence human review",
    "fraud": "material contradictions declared date damage description repair estimate history fraud review",
    "deductible": "deductible subtracted covered claim accepted eligible repair amount",
}


def _tokens(text: str) -> list[str]:
    out = []
    for tok in normalize(text).split():
        if tok in _STOPWORDS or len(tok) < 2:
            continue
        if len(tok) > 4 and tok.endswith("s"):
            tok = tok[:-1]
        out.append(tok)
    return out


def _excluded_subject(text: str) -> Optional[str]:
    """'Mechanical failure without an insured collision is excluded ...' -> 'mechanical failure'."""
    m = re.search(r"^(.*?)\s+(?:is|are)\s+excluded\b", text, re.IGNORECASE)
    if not m:
        return None
    subject = re.split(r"\s+(?:without|unless|except)\b", m.group(1), flags=re.IGNORECASE)[0]
    return normalize(subject) or None


class ContractIndex:
    """BM25 index over the clauses of one contract (built once, reused per claim)."""

    def __init__(self, clauses: list[dict[str, str]]):
        self.clauses = clauses
        self._bm25 = BM25Okapi([_tokens(c["title"] + " " + c["text"]) for c in clauses]) if clauses else None

    def search(self, query: str) -> list[tuple[dict[str, str], float]]:
        if not self._bm25:
            return []
        scores = self._bm25.get_scores(_tokens(query))
        ranked = sorted(zip(self.clauses, scores), key=lambda x: -x[1])
        return [(c, float(s)) for c, s in ranked]


def run(index: ContractIndex, incident_type: Optional[str]) -> list[Evidence]:
    type_phrase = (incident_type or "incident").replace("_", " ")
    found: dict[str, dict] = {}
    for topic, template in TOPIC_QUERIES.items():
        query = template.format(type=type_phrase)
        ranked = index.search(query)
        if not ranked or ranked[0][1] <= 0:
            continue
        clause, top = ranked[0]
        second = ranked[1][1] if len(ranked) > 1 else 0.0
        margin = top / (top + max(second, 0.0)) if top > 0 else 0.0  # 0.5 = tie, 1.0 = clear winner
        entry = found.setdefault(clause["clause_id"], {"clause": clause, "topics": [], "scores": {},
                                                        "queries": {}, "margins": []})
        entry["topics"].append(topic)
        entry["scores"][topic] = round(top, 3)
        entry["queries"][topic] = query
        entry["margins"].append(margin)

    evidences: list[Evidence] = []
    for clause_id, entry in sorted(found.items()):
        clause = entry["clause"]
        text_norm = normalize(clause["title"] + " " + clause["text"])
        excluded = _excluded_subject(clause["text"])
        confidence = round(min(entry["margins"]), 3)
        evidences.append(Evidence(
            evidence_id=f"ev-contract-{clause_id.lower()}", source_type="contract",
            source_ref=f"auto-policy-synthetic.md#{clause_id}",
            claim=f"Clause {clause_id} - {clause['title']} : {clause['text']}",
            confidence=max(0.5, confidence),
            attributes={
                "clause_id": clause_id, "title": clause["title"], "text": clause["text"],
                "topics": entry["topics"], "bm25_scores": entry["scores"], "queries": entry["queries"],
                "mentions_type": normalize(type_phrase) in text_norm,
                "excluded_subject": excluded,
                "excludes_type": bool(excluded and normalize(type_phrase) in excluded),
                "retrieval": "bm25-okapi",
            },
        ))
    return evidences
