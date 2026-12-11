"""Pydantic data models: Evidence, EvidenceStore and Decision.

The EvidenceStore matches ``contracts/evidence-store.schema.json``: the required
fields (claim_id, domain, evidences, fraud, consistency) keep the official
shape. Extra fields (``details``, ``errors``) only add structure on top; the
schema allows additional properties.
"""

from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

SourceType = Literal["form", "image", "pdf", "audio", "contract"]
ErrorState = Literal[
    "invalid_input",       # incomplete claim or unsupported file type
    "low_quality",         # unusable image, audio or document
    "extraction_failed",   # partial or failed extraction
    "citation_invalid",    # a cited evidence does not exist in the EvidenceStore
    "needs_human_review",  # ambiguity, high risk or insufficient confidence
]
DecisionLabel = Literal["covered", "not_covered", "undetermined"]
Route = Literal["automatic", "human_review", "fraud_review"]
FraudRisk = Literal["low", "medium", "high", "unknown"]
ConsistencyStatus = Literal["consistent", "ambiguous", "inconsistent"]
IssueSeverity = Literal["info", "soft", "hard"]


class Evidence(BaseModel):
    """One checked fact, with where it comes from and how sure we are."""

    evidence_id: str = Field(pattern=r"^ev-[a-z0-9-]+$")
    source_type: SourceType
    source_ref: str = ""
    claim: str
    confidence: float = Field(ge=0, le=1)
    attributes: dict[str, Any] = Field(default_factory=dict)


class PipelineError(BaseModel):
    """A visible error state. The pipeline records it and keeps going."""

    state: ErrorState
    step: str
    message: str
    evidence_ids: list[str] = Field(default_factory=list)


class FraudSignal(BaseModel):
    code: str
    weight: float
    reason: str
    evidence_ids: list[str] = Field(default_factory=list)


class FraudAssessment(BaseModel):
    score: float = Field(default=0.0, ge=0, le=1)
    signals: list[str] = Field(default_factory=list)  # human-readable (schema field)
    risk: FraudRisk = "low"
    threshold: float = 0.5
    details: list[FraudSignal] = Field(default_factory=list)


class ConsistencyIssue(BaseModel):
    code: str
    severity: IssueSeverity
    message: str
    evidence_ids: list[str] = Field(default_factory=list)


class ConsistencyReport(BaseModel):
    status: ConsistencyStatus = "consistent"
    issues: list[str] = Field(default_factory=list)  # human-readable (schema field)
    details: list[ConsistencyIssue] = Field(default_factory=list)

    def has(self, code: str) -> bool:
        return any(i.code == code for i in self.details)

    def get(self, code: str) -> Optional[ConsistencyIssue]:
        return next((i for i in self.details if i.code == code), None)


class EvidenceStore(BaseModel):
    """The single "box of proofs" every step writes into and the arbiter reads."""

    claim_id: str
    domain: Literal["auto"] = "auto"
    evidences: list[Evidence] = Field(default_factory=list)
    fraud: FraudAssessment = Field(default_factory=FraudAssessment)
    consistency: ConsistencyReport = Field(default_factory=ConsistencyReport)
    errors: list[PipelineError] = Field(default_factory=list)

    # -- helpers used by the downstream steps (they never touch raw files) --
    def add(self, evidence: Evidence) -> Evidence:
        if self.get(evidence.evidence_id) is not None:
            raise ValueError(f"duplicate evidence id {evidence.evidence_id}")
        self.evidences.append(evidence)
        return evidence

    def get(self, evidence_id: str) -> Optional[Evidence]:
        return next((e for e in self.evidences if e.evidence_id == evidence_id), None)

    def attr(self, evidence_id: str, key: str, default: Any = None) -> Any:
        ev = self.get(evidence_id)
        return ev.attributes.get(key, default) if ev else default

    def by_prefix(self, prefix: str) -> list[Evidence]:
        return [e for e in self.evidences if e.evidence_id.startswith(prefix)]

    def ids(self) -> set[str]:
        return {e.evidence_id for e in self.evidences}

    def clauses(self) -> list[Evidence]:
        return [e for e in self.evidences if e.source_type == "contract" and "clause_id" in e.attributes]

    def clause_ids(self) -> set[str]:
        return {e.attributes["clause_id"] for e in self.clauses()}

    def clause_for_topic(self, topic: str) -> Optional[Evidence]:
        return next((c for c in self.clauses() if topic in c.attributes.get("topics", [])), None)

    def add_error(self, state: ErrorState, step: str, message: str, evidence_ids: Optional[list[str]] = None) -> None:
        self.errors.append(PipelineError(state=state, step=step, message=message, evidence_ids=evidence_ids or []))

    def error_states(self) -> list[str]:
        seen: list[str] = []
        for e in self.errors:
            if e.state not in seen:
                seen.append(e.state)
        return seen

    def schema_dict(self) -> dict[str, Any]:
        """The store as plain JSON-ready data (used for schema validation and export)."""
        return self.model_dump(mode="json")


class Decision(BaseModel):
    """Final output for one claim (format of RESULTS_EXPECTATIONS.md plus traces)."""

    claim_id: str
    decision: DecisionLabel
    route: Route
    fraud_score: float
    fraud_risk: FraudRisk
    fraud_signals: list[str] = Field(default_factory=list)
    eligible_amount_eur: Optional[float] = None
    citations: list[str] = Field(default_factory=list)
    confidence: float = Field(ge=0, le=1)
    needs_human_review: bool
    explanation: str
    reasons: list[str] = Field(default_factory=list)       # rule trace, in order
    error_states: list[str] = Field(default_factory=list)
    timings_ms: dict[str, float] = Field(default_factory=dict)
