"""VeriClaim HTTP API (FastAPI). Serves the pipeline to the web pages in ``web/``.

Run:   uvicorn api.main:app --port 8000      then open http://localhost:8000/docs

Endpoints
- GET  /api/health                              status, vision model availability
- GET  /api/sets                                labelled claim sets available (dev, heldout)
- GET  /api/sets/{set}/claims                   claims of a set (inputs only)
- GET  /api/sets/{set}/policies                 policies of a set (for the claim form)
- GET  /api/sets/{set}/results[?refresh=true]   decisions for every claim of the set
- GET  /api/sets/{set}/claims/{claim_id}        one claim: inputs, decision, EvidenceStore, expected label, reviews
- GET  /api/sets/{set}/file?path=...             an attachment (photo, quote) for display (also /files/{path})
- GET  /api/sets/{set}/vision?path=...           the photo with the YOLO damage boxes drawn on it (also /vision/{path})
- POST /api/sets/{set}/claims/{claim_id}/review a claims handler's review (audit trail in results/reviews.json)
- GET  /api/reviews                             all reviews
- GET  /api/metrics/{set}                       results/metrics-{set}.json (run scripts/evaluate.py first)
- POST /api/claims/upload                       decide a new claim sent as a form with files

The API never changes a decision itself: a reviewer's action is stored next
to the automatic decision, so both remain visible.
"""

from __future__ import annotations

import io
import json
import shutil
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal, Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from vericlaim import config, vision
from vericlaim.letter import draft_letter
from vericlaim.coordinator import ClaimResult, Pipeline
from vericlaim.ingest import load_claims, load_contract, load_json, load_policies

SETS: dict[str, dict[str, Path]] = {
    "dev": {"claims": config.SYNTHETIC_DIR / "claims.json", "policies": config.SYNTHETIC_DIR / "policies.json",
            "expected": config.SYNTHETIC_DIR / "expected-results.json"},
    "heldout": {"claims": config.DATA_DIR / "heldout" / "claims.json",
                "policies": config.DATA_DIR / "heldout" / "policies.json",
                "expected": config.DATA_DIR / "heldout" / "expected-results.json"},
}
REVIEWS_PATH = config.RESULTS_DIR / "reviews.json"
WEB_DIR = config.REPO_ROOT / "web"
UPLOAD_MAX_BYTES = 15 * 1024 * 1024
UPLOAD_EXT = {".jpg", ".jpeg", ".png", ".webp", ".svg", ".pdf", ".txt"}

app = FastAPI(title="VeriClaim API", version="0.1.0",
              description="Traceable multimodal auto-claim decisions: evidence, blind arbiter, explainable fraud score.")
app.add_middleware(CORSMiddleware, allow_origin_regex=r"https?://(localhost|127\.0\.0\.1)(:\d+)?",
                   allow_methods=["*"], allow_headers=["*"])

_lock = threading.Lock()
_cache: dict[str, dict[str, ClaimResult]] = {}


# --------------------------------------------------------------------------- helpers

def _set(name: str) -> dict[str, Path]:
    if name not in SETS:
        raise HTTPException(404, f"unknown set '{name}' (use: {', '.join(SETS)})")
    if not SETS[name]["claims"].is_file():
        raise HTTPException(404, f"set '{name}' has no claims.json yet")
    return SETS[name]


def _results(name: str, refresh: bool = False) -> dict[str, ClaimResult]:
    s = _set(name)
    with _lock:
        if refresh or name not in _cache:
            pipe = Pipeline(load_policies(s["policies"]), load_contract(config.DEFAULT_CONTRACT), s["claims"].parent)
            _cache[name] = {r.claim_id: r for r in pipe.run_all(load_claims(s["claims"]))}
        return _cache[name]


def _expected(name: str) -> dict[str, dict]:
    p = SETS[name]["expected"]
    return {e["claim_id"]: e for e in load_json(p)} if p.is_file() else {}


def _safe_path(name: str, rel: str) -> Path:
    """Resolve an attachment path and refuse anything outside data/."""
    base = _set(name)["claims"].parent
    path = (base / rel).resolve()
    data_root = config.DATA_DIR.resolve()
    if data_root not in path.parents or not path.is_file():
        raise HTTPException(404, "file not found")
    return path


def _load_reviews() -> list[dict[str, Any]]:
    if REVIEWS_PATH.is_file():
        try:
            return json.loads(REVIEWS_PATH.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return []
    return []


def _claim_inputs(raw: dict[str, Any]) -> dict[str, Any]:
    inc = raw.get("incident", {})
    return {"claim_id": raw.get("claim_id"), "policy_id": raw.get("policy_id"), "incident_date": inc.get("date"),
            "incident_type": inc.get("type"), "description": inc.get("description"),
            "amount_claimed_eur": raw.get("estimated_amount_eur", inc.get("estimated_amount_eur")),
            "attachments": [a.get("path") if isinstance(a, dict) else a for a in raw.get("attachments", [])]}


# --------------------------------------------------------------------------- endpoints

@app.get("/api/health")
def health() -> dict[str, Any]:
    return {"status": "ok", "vision_model": vision.available(), "vision_note": vision.unavailable_reason() or None,
            "upload_enabled": _UPLOAD_ENABLED, "sets": [n for n, s in SETS.items() if s["claims"].is_file()]}


@app.get("/api/sets")
def sets() -> list[dict[str, Any]]:
    out = []
    for n, s in SETS.items():
        if s["claims"].is_file():
            out.append({"name": n, "claims": len(load_claims(s["claims"])), "has_labels": s["expected"].is_file()})
    return out


@app.get("/api/sets/{name}/claims")
def list_claims(name: str) -> list[dict[str, Any]]:
    return [_claim_inputs(c) for c in load_claims(_set(name)["claims"])]


@app.get("/api/sets/{name}/results")
def list_results(name: str, refresh: bool = False) -> list[dict[str, Any]]:
    expected = _expected(name)
    out = []
    for cid, r in _results(name, refresh).items():
        d = r.decision.model_dump(mode="json")
        e = expected.get(cid)
        d["expected"] = ({"decision": e["coverage_decision"], "route": e["route"], "fraud_risk": e["fraud_risk"]}
                         if e else None)
        out.append(d)
    return out


@app.get("/api/sets/{name}/claims/{claim_id}")
def claim_detail(name: str, claim_id: str) -> dict[str, Any]:
    raw = next((c for c in load_claims(_set(name)["claims"]) if c.get("claim_id") == claim_id), None)
    if raw is None:
        raise HTTPException(404, f"claim {claim_id} not found")
    r = _results(name).get(claim_id)
    return {"claim": _claim_inputs(raw), "decision": r.decision.model_dump(mode="json") if r else None,
            "evidence_store": r.store.schema_dict() if r else None, "expected": _expected(name).get(claim_id),
            "letter": draft_letter(r.decision, r.store).to_dict() if r else None,
            "reviews": [v for v in _load_reviews() if v["set"] == name and v["claim_id"] == claim_id]}


@app.get("/api/sets/{name}/policies")
def list_policies(name: str) -> list[dict[str, Any]]:
    """Policies of a set (id, product, dates, guarantees, deductible), for the claim form."""
    keys = ("policy_id", "product", "effective_from", "effective_to", "coverage", "deductible_eur")
    return [{k: p.get(k) for k in keys} for p in load_json(_set(name)["policies"])]


# Attachment paths can contain "../" (the official claims point to ../sample-claim/).
# Browsers collapse "../" inside a URL path, so the web pages send it as ?path= instead.
@app.get("/api/sets/{name}/file")
def get_file_q(name: str, path: str) -> FileResponse:
    return FileResponse(_safe_path(name, path))


@app.get("/api/sets/{name}/files/{rel:path}")
def get_file(name: str, rel: str) -> FileResponse:
    return FileResponse(_safe_path(name, rel))


@app.get("/api/sets/{name}/vision")
def vision_overlay_q(name: str, path: str) -> Response:
    return vision_overlay(name, path)


@app.get("/api/sets/{name}/vision/{rel:path}")
def vision_overlay(name: str, rel: str) -> Response:
    from PIL import Image, ImageDraw, ImageFont

    path = _safe_path(name, rel)
    if path.suffix.lower() == ".svg":
        raise HTTPException(400, "SVG test images are read from their caption, not by the vision model")
    det = vision.detect(path)
    if det is None:
        raise HTTPException(503, vision.unavailable_reason() or "vision model unavailable")
    with Image.open(path) as im:
        img = im.convert("RGB")
    draw = ImageDraw.Draw(img)
    width = max(2, img.width // 300)
    size = max(14, img.width // 55)
    try:
        font = ImageFont.load_default(size=size)
    except TypeError:  # Pillow < 10.1
        font = ImageFont.load_default()
    for d in det["detections"]:
        x0, y0, x1, y1 = d["box_xyxy"]
        draw.rectangle((x0, y0, x1, y1), outline=(230, 40, 40), width=width)
        label = f"{d['label']} {d['confidence']:.2f}"
        tx0, ty0, tx1, ty1 = draw.textbbox((0, 0), label, font=font)
        top = max(0, y0 - (ty1 - ty0) - 8)
        draw.rectangle((x0, top, x0 + (tx1 - tx0) + 8, top + (ty1 - ty0) + 8), fill=(230, 40, 40))
        draw.text((x0 + 4, top + 2 - ty0), label, fill=(255, 255, 255), font=font)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=88)
    return Response(buf.getvalue(), media_type="image/jpeg")


class Review(BaseModel):
    action: Literal["approve", "reject", "request_information", "escalate_fraud"]
    reviewer: str = Field(min_length=1, max_length=80)
    note: str = Field(default="", max_length=2000)
    final_decision: Optional[Literal["covered", "not_covered", "undetermined"]] = None
    final_amount_eur: Optional[float] = Field(default=None, ge=0)


@app.post("/api/sets/{name}/claims/{claim_id}/review")
def add_review(name: str, claim_id: str, review: Review) -> dict[str, Any]:
    r = _results(name).get(claim_id)
    if r is None:
        raise HTTPException(404, f"claim {claim_id} not found")
    entry = {"set": name, "claim_id": claim_id, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
             "automatic_decision": r.decision.decision, "automatic_route": r.decision.route,
             **review.model_dump()}
    with _lock:
        reviews = _load_reviews()
        reviews.append(entry)
        REVIEWS_PATH.parent.mkdir(parents=True, exist_ok=True)
        REVIEWS_PATH.write_text(json.dumps(reviews, indent=2, ensure_ascii=False), encoding="utf-8")
    return entry


@app.get("/api/reviews")
def all_reviews() -> list[dict[str, Any]]:
    return _load_reviews()


@app.get("/api/metrics/{name}")
def metrics(name: str) -> dict[str, Any]:
    p = config.RESULTS_DIR / f"metrics-{name}.json"
    if not p.is_file():
        raise HTTPException(404, f"no metrics yet: run `python scripts/evaluate.py {name}`")
    return json.loads(p.read_text(encoding="utf-8"))


# --------------------------------------------------------------------------- upload (needs python-multipart)

try:
    import python_multipart  # noqa: F401  (python-multipart, required by FastAPI for forms)
    _UPLOAD_ENABLED = True
except ImportError:
    _UPLOAD_ENABLED = False

if _UPLOAD_ENABLED:
    from fastapi import File, Form, UploadFile

    @app.post("/api/claims/upload")
    async def upload_claim(
        policy_id: str = Form(...), incident_date: str = Form(...), incident_type: str = Form(...),
        description: str = Form(...), amount_claimed_eur: float = Form(...), policies_set: str = Form("dev"),
        files: list[UploadFile] = File(default=[]),
    ) -> dict[str, Any]:
        s = _set(policies_set)
        tmp = Path(tempfile.mkdtemp(prefix="vericlaim-"))
        try:
            names = []
            for i, f in enumerate(files):
                ext = Path(f.filename or "").suffix.lower()
                if ext not in UPLOAD_EXT:
                    raise HTTPException(400, f"unsupported file type: {f.filename}")
                data = await f.read(UPLOAD_MAX_BYTES + 1)
                if len(data) > UPLOAD_MAX_BYTES:
                    raise HTTPException(413, f"file too large: {f.filename}")
                name = f"upload_{i + 1}{ext}"
                (tmp / name).write_bytes(data)
                names.append(name)
            raw = {"claim_id": f"CLM-UPLOAD-{datetime.now(timezone.utc):%Y%m%d%H%M%S}", "policy_id": policy_id,
                   "incident": {"date": incident_date, "type": incident_type, "description": description},
                   "estimated_amount_eur": amount_claimed_eur, "attachments": names, "reported_by": "policyholder"}
            pipe = Pipeline(load_policies(s["policies"]), load_contract(config.DEFAULT_CONTRACT), tmp)
            r = pipe.run_claim(raw)
            return {"claim": _claim_inputs(raw), "decision": r.decision.model_dump(mode="json"),
                    "evidence_store": r.store.schema_dict(), "letter": draft_letter(r.decision, r.store).to_dict()}
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


# --------------------------------------------------------------------------- web pages

if (WEB_DIR / "index.html").is_file():
    app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
