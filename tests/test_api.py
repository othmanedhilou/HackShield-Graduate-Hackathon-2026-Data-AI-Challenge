"""API tests (FastAPI TestClient). Skipped if httpx is not installed."""

from __future__ import annotations

import os

import pytest

os.environ["VERICLAIM_YOLO"] = "0"
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from api import main  # noqa: E402

client = TestClient(main.app)


def test_health():
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"


def test_dev_results_match_expected():
    rows = client.get("/api/sets/dev/results").json()
    assert len(rows) == 4
    for d in rows:
        assert (d["decision"], d["route"]) == (d["expected"]["decision"], d["expected"]["route"])


def test_claim_detail_has_evidence_and_citations():
    body = client.get("/api/sets/dev/claims/CLM-SYN-001").json()
    ids = {e["evidence_id"] for e in body["evidence_store"]["evidences"]}
    assert body["decision"]["eligible_amount_eur"] == 1550
    assert all(c in ids or c.startswith("C-") for c in body["decision"]["citations"])


@pytest.mark.parametrize("path", ["/api/sets/dev/files/../../README.md",
                                  "/api/sets/dev/files/..%2F..%2F..%2Fvericlaim%2Fconfig.py",
                                  "/api/sets/nope/claims", "/api/sets/dev/claims/NOPE"])
def test_refuses_unknown_or_outside_paths(path):
    assert client.get(path).status_code == 404


def test_review_is_stored_next_to_automatic_decision(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "REVIEWS_PATH", tmp_path / "reviews.json")
    r = client.post("/api/sets/dev/claims/CLM-SYN-002/review",
                    json={"action": "request_information", "reviewer": "pytest", "note": "need the quote"})
    assert r.status_code == 200
    assert r.json()["automatic_route"] == "human_review"
    assert client.get("/api/reviews").json()[0]["reviewer"] == "pytest"


def test_review_rejects_bad_action():
    r = client.post("/api/sets/dev/claims/CLM-SYN-002/review", json={"action": "pay_everything", "reviewer": "x"})
    assert r.status_code == 422


@pytest.mark.skipif(not main._UPLOAD_ENABLED, reason="python-multipart not installed")
def test_upload_new_claim():
    root = main.config.DATA_DIR / "sample-claim"
    files = [("files", ("left.svg", (root / "damage-left-side.svg").read_bytes(), "image/svg+xml")),
             ("files", ("devis.txt", (root / "repair-estimate.txt").read_bytes(), "text/plain"))]
    form = {"policy_id": "POL-SYN-AUTO-001", "incident_date": "2026-11-17", "incident_type": "collision",
            "description": "Choc lateral gauche en stationnement.", "amount_claimed_eur": "1850"}
    r = client.post("/api/claims/upload", data=form, files=files)
    assert r.status_code == 200
    assert r.json()["decision"]["decision"] == "covered"


def test_policies_for_form():
    pols = client.get("/api/sets/dev/policies").json()
    assert {p["policy_id"] for p in pols} >= {"POL-SYN-AUTO-001", "POL-SYN-AUTO-004"}
    assert all("coverage" in p and "deductible_eur" in p for p in pols)


def test_file_by_query_path_keeps_dotdot():
    # Attachments of the official claims point to ../sample-claim/; browsers drop ".." in URL paths.
    r = client.get("/api/sets/dev/file", params={"path": "../sample-claim/repair-estimate.txt"})
    assert r.status_code == 200 and "1850" in r.text
    assert client.get("/api/sets/dev/file", params={"path": "../../README.md"}).status_code == 404
