"""Automated tests: the 4 official cases, the schema, the blind arbiter,
the citation validator, and perturbations (missing file, shifted date,
changed amount, unreadable file, wording variations).

Run:  python -m pytest -q
"""

from __future__ import annotations

import copy
import json
import os
import shutil
from pathlib import Path

import jsonschema
import pytest

os.environ["VERICLAIM_YOLO"] = "0"  # tests must pass without the vision model

from vericlaim import arbiter, citations, config  # noqa: E402
from vericlaim.coordinator import Pipeline  # noqa: E402
from vericlaim.ingest import load_claims, load_contract, load_json, load_policies  # noqa: E402
from vericlaim.models import EvidenceStore  # noqa: E402

EXPECTED = {e["claim_id"]: e for e in load_json(config.DEFAULT_EXPECTED)}
CLAIMS = load_claims(config.DEFAULT_CLAIMS)
SCHEMA = json.loads(config.SCHEMA_PATH.read_text(encoding="utf-8"))


def new_pipeline(base_dir: Path = config.SYNTHETIC_DIR) -> Pipeline:
    return Pipeline(load_policies(config.DEFAULT_POLICIES), load_contract(config.DEFAULT_CONTRACT),
                    base_dir, use_yolo=False)


@pytest.fixture(scope="module")
def official():
    return {r.claim_id: r for r in new_pipeline().run_all(CLAIMS)}


def claim(n: int, **changes) -> dict:
    """Copy of official claim n (1-4) with changes; incident fields via incident_<key>."""
    c = copy.deepcopy(CLAIMS[n - 1])
    c["claim_id"] = f"CLM-TEST-{n:03d}"
    for key, value in changes.items():
        if key.startswith("incident_"):
            c["incident"][key[len("incident_"):]] = value
        else:
            c[key] = value
    return c


# --- the 4 official cases ------------------------------------------------------------

@pytest.mark.parametrize("claim_id", sorted(EXPECTED))
def test_official_case(official, claim_id):
    d, exp = official[claim_id].decision, EXPECTED[claim_id]
    assert d.decision == exp["coverage_decision"]
    assert d.route == exp["route"]
    assert d.fraud_risk == exp["fraud_risk"]
    for c in exp["required_citations"]:
        assert c in d.citations


def test_case_001_payout(official):
    assert official["CLM-SYN-001"].decision.eligible_amount_eur == 1550


def test_case_002_no_amount_guessed(official):
    assert official["CLM-SYN-002"].decision.eligible_amount_eur is None


def test_case_003_no_accusation(official):
    d = official["CLM-SYN-003"].decision
    assert d.route == "fraud_review" and "pas une preuve" in d.explanation
    assert {"quote_before_incident", "claimed_far_above_quote"} <= {s.split(" ")[0] for s in d.fraud_signals}


@pytest.mark.parametrize("claim_id", sorted(EXPECTED))
def test_store_matches_official_schema(official, claim_id):
    store = official[claim_id].store
    jsonschema.validate(store.schema_dict(), SCHEMA)
    assert official[claim_id].schema_errors == []


@pytest.mark.parametrize("claim_id", sorted(EXPECTED))
def test_every_citation_exists(official, claim_id):
    r = official[claim_id]
    assert r.decision.citations
    assert citations.check_decision(r.decision, r.store) == []


# --- blind arbiter ----------------------------------------------------------------------

def test_arbiter_is_blind_raw_files_deleted(tmp_path):
    """Build stores, delete every raw file, re-run the arbiter from JSON only."""
    shutil.copytree(config.DATA_DIR / "synthetic-dataset", tmp_path / "synthetic-dataset")
    shutil.copytree(config.DATA_DIR / "sample-claim", tmp_path / "sample-claim")
    results = new_pipeline(tmp_path / "synthetic-dataset").run_all(CLAIMS)
    saved = {r.claim_id: (r.store.model_dump_json(), r.decision) for r in results}

    shutil.rmtree(tmp_path / "synthetic-dataset")
    shutil.rmtree(tmp_path / "sample-claim")
    assert not any(tmp_path.iterdir())

    for claim_id, (store_json, original) in saved.items():
        again = arbiter.decide(EvidenceStore.model_validate_json(store_json))
        assert (again.decision, again.route, again.eligible_amount_eur, again.citations) == \
               (original.decision, original.route, original.eligible_amount_eur, original.citations)


# --- citation validator ----------------------------------------------------------------

def test_invented_citations_are_rejected(official):
    r = official["CLM-SYN-001"]
    store = r.store.model_copy(deep=True)
    fake = r.decision.model_copy(update={"citations": r.decision.citations + ["ev-does-not-exist", "C-99"]})
    checked = citations.enforce(fake, store)
    assert "citation_invalid" in store.error_states()
    assert "ev-does-not-exist" not in checked.citations and "C-99" not in checked.citations
    assert checked.route == "human_review" and checked.decision == "undetermined"
    assert checked.eligible_amount_eur is None


def test_clause_not_retrieved_cannot_be_cited(official):
    r = official["CLM-SYN-001"]
    store = r.store.model_copy(deep=True)
    store.evidences = [e for e in store.evidences if e.attributes.get("clause_id") != "C-05"]
    assert "C-05" in citations.invalid_citations(r.decision.citations, store)


# --- perturbations -----------------------------------------------------------------------

def test_missing_quote_goes_to_human_review():
    c = claim(1, attachments=["../sample-claim/damage-left-side.svg"])
    d = new_pipeline().run_claim(c).decision
    assert (d.decision, d.route, d.eligible_amount_eur) == ("undetermined", "human_review", None)
    assert "C-03" in d.citations and d.fraud_risk == "unknown"


def test_date_outside_policy_is_not_covered():
    d = new_pipeline().run_claim(claim(1, incident_date="2027-02-10")).decision
    assert (d.decision, d.route) == ("not_covered", "automatic")
    assert "C-01" in d.citations


def test_slightly_higher_amount_needs_human():
    d = new_pipeline().run_claim(claim(1, estimated_amount_eur=2200)).decision
    assert d.route == "human_review" and d.fraud_risk == "low"


def test_much_higher_amount_raises_fraud_signal_but_alone_is_not_fraud_review():
    d = new_pipeline().run_claim(claim(1, estimated_amount_eur=3000)).decision
    assert d.fraud_score == pytest.approx(0.4) and d.fraud_risk == "medium"
    assert d.route == "human_review"


def test_listed_but_missing_file_is_invalid_input():
    c = claim(1, attachments=["../sample-claim/damage-left-side.svg", "../sample-claim/does-not-exist.txt"])
    d = new_pipeline().run_claim(c).decision
    assert "invalid_input" in d.error_states and d.route == "human_review"


def test_unreadable_file_is_low_quality(tmp_path):
    empty = tmp_path / "devis.txt"
    empty.write_bytes(b"")
    c = claim(1, attachments=["../sample-claim/damage-left-side.svg", str(empty)])
    d = new_pipeline().run_claim(c).decision
    assert "low_quality" in d.error_states and d.route == "human_review"


def test_unsupported_file_type_is_invalid_input(tmp_path):
    odd = tmp_path / "video.mov"
    odd.write_bytes(b"x" * 10)
    c = claim(1, attachments=["../sample-claim/damage-left-side.svg", "../sample-claim/repair-estimate.txt", str(odd)])
    assert "invalid_input" in new_pipeline().run_claim(c).decision.error_states


def test_vague_description_alone_does_not_trigger_fraud_review():
    c = claim(1, incident_description="Alleged scratch overnight on the left door.")
    d = new_pipeline().run_claim(c).decision
    assert d.fraud_score == pytest.approx(0.1) and d.route != "fraud_review"


def test_description_contradicting_type_goes_to_human():
    d = new_pipeline().run_claim(claim(1, incident_description="Panne moteur sur l'autoroute.")).decision
    assert (d.decision, d.route) == ("undetermined", "human_review")


def test_event_not_in_contract_goes_to_human():
    d = new_pipeline().run_claim(claim(1, incident_description="Incendie du vehicule sur le parking.")).decision
    assert d.route == "human_review"


def test_french_accented_description_is_understood():
    d = new_pipeline().run_claim(claim(1, incident_description="Choc latéral gauche en manœuvre de stationnement.")).decision
    assert (d.decision, d.eligible_amount_eur) == ("covered", 1550)


def test_collision_on_third_party_only_policy_is_not_covered():
    c = claim(1, policy_id="POL-SYN-AUTO-004")
    d = new_pipeline().run_claim(c).decision
    assert (d.decision, d.route) == ("not_covered", "automatic")


def test_unknown_policy_is_invalid_input():
    d = new_pipeline().run_claim(claim(1, policy_id="POL-NOPE")).decision
    assert "invalid_input" in d.error_states and d.route == "human_review"


def test_case_003_alone_still_fraud_review():
    """Duplicate history is order-based; 003 must still be flagged on its own."""
    d = new_pipeline().run_claim(copy.deepcopy(CLAIMS[2])).decision
    assert d.route == "fraud_review"


def test_duplicate_photo_only_flags_the_later_claim(official):
    assert "duplicate_photo" not in " ".join(official["CLM-SYN-001"].decision.fraud_signals)
    assert "duplicate_photo" in " ".join(official["CLM-SYN-003"].decision.fraud_signals)


def test_real_photo_without_vision_model_goes_to_human(tmp_path):
    from PIL import Image
    import random
    random.seed(0)
    img = Image.new("RGB", (400, 300))
    img.putdata([(random.randrange(256), random.randrange(256), random.randrange(256)) for _ in range(400 * 300)])
    photo = tmp_path / "photo.jpg"
    img.save(photo)
    c = claim(1, attachments=[str(photo), "../sample-claim/repair-estimate.txt"])
    d = new_pipeline().run_claim(c).decision
    assert "extraction_failed" in d.error_states and d.route == "human_review"


def test_disabled_vision_ignores_cache(tmp_path, monkeypatch):
    # The degraded mode "no vision model" must not read results saved by an earlier run.
    import json as _json
    from vericlaim import config as _config, vision
    img = tmp_path / "p.jpg"
    img.write_bytes(b"not really a jpeg")
    monkeypatch.setattr(_config, "YOLO_CACHE_DIR", tmp_path)
    (tmp_path / f"{vision.sha256_file(img)}.json").write_text(_json.dumps({"detections": []}), encoding="utf-8")
    monkeypatch.setenv("VERICLAIM_YOLO", "1")
    assert vision.detect(img) == {"detections": []}
    monkeypatch.setenv("VERICLAIM_YOLO", "0")
    assert vision.detect(img) is None
