"""Settlement-letter tests: right content per case, only cited clauses, never an accusation."""

from pathlib import Path

import pytest

from vericlaim import config
from vericlaim.coordinator import Pipeline
from vericlaim.ingest import load_claims, load_contract, load_policies
from vericlaim.letter import draft_letter, validate_letter

DATA = Path(__file__).resolve().parents[1] / "data" / "synthetic-dataset"


@pytest.fixture(scope="module")
def results():
    pipe = Pipeline(load_policies(DATA / "policies.json"), load_contract(config.DEFAULT_CONTRACT), DATA,
                    use_yolo=False)
    return {r.decision.claim_id: r for r in pipe.run_all(load_claims(DATA / "claims.json"))}


@pytest.mark.parametrize("cid, must_contain, clauses", [
    ("CLM-SYN-001", ["pris en charge", "1 550 €", "300 €"], ["C-01", "C-05"]),
    ("CLM-SYN-002", ["examiné par un gestionnaire", "devis de réparation"], ["C-03"]),
    ("CLM-SYN-003", ["vérification complémentaire", "ne préjuge pas"], []),
    ("CLM-SYN-004", ["ne peut pas être pris en charge", "exclu"], ["C-02"]),
])
def test_official_letters(results, cid, must_contain, clauses):
    r = results[cid]
    letter = draft_letter(r.decision, r.store)
    assert letter.valid and not letter.problems
    for text in must_contain:
        assert text in letter.text
    assert letter.citations == clauses
    assert "Brouillon" in letter.text  # always a draft for a human, never sent automatically


def test_fraud_letter_never_accuses(results):
    text = draft_letter(results["CLM-SYN-003"].decision, results["CLM-SYN-003"].store).text.lower()
    assert "fraud" not in text and "9 800" not in text


def test_invented_clause_is_rejected(results):
    r = results["CLM-SYN-001"]
    problems = validate_letter("Selon la clause C-09, vous serez indemnisé.", r.decision, r.store)
    assert any("C-09" in p for p in problems)
    problems = validate_letter("Votre dossier est frauduleux.", r.decision, r.store)
    assert any("accusing" in p for p in problems)


def test_api_returns_letter():
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient
    from api import main
    body = TestClient(main.app).get("/api/sets/dev/claims/CLM-SYN-001").json()
    assert body["letter"]["valid"] and "1 550 €" in body["letter"]["text"]
