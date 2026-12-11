"""Load claims, policies and the contract, and validate the claim's inputs.

This is step 1 of the pipeline (Validation). It never decides anything: it
loads the files, normalises the two claim formats found in the repo, and
records visible error states:

- ``invalid_input``: a required field is missing, the policy is unknown,
  an attachment is listed but missing, or its file type is not supported;
- ``low_quality``: a file exists but is empty or unreadable.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Optional

IMAGE_EXT = {".svg", ".jpg", ".jpeg", ".png", ".webp", ".bmp"}
DOCUMENT_EXT = {".txt", ".pdf"}
AUDIO_EXT = {".mp3", ".wav", ".m4a", ".ogg"}


@dataclass
class Attachment:
    path: Path
    kind: str                 # "image" | "document" | "audio" | "unsupported"
    exists: bool
    readable: bool
    error: Optional[str] = None

    @property
    def name(self) -> str:
        return self.path.name


@dataclass
class ClaimBundle:
    """Everything the specialists need for one claim, after validation."""

    claim_id: str
    raw: dict[str, Any]
    policy_id: Optional[str]
    policy: Optional[dict[str, Any]]
    incident_date: Optional[date]
    incident_type: Optional[str]
    description: str
    amount_claimed: Optional[float]
    domain: str
    attachments: list[Attachment] = field(default_factory=list)
    errors: list[tuple[str, str]] = field(default_factory=list)  # (state, message)

    def images(self) -> list[Attachment]:
        return [a for a in self.attachments if a.kind == "image" and a.exists and a.readable]

    def documents(self) -> list[Attachment]:
        return [a for a in self.attachments if a.kind == "document" and a.exists and a.readable]


def load_json(path: Path) -> Any:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def load_claims(path: Path) -> list[dict[str, Any]]:
    data = load_json(path)
    return data if isinstance(data, list) else [data]


def load_policies(path: Path) -> dict[str, dict[str, Any]]:
    data = load_json(path)
    items = data if isinstance(data, list) else [data]
    return {p["policy_id"]: p for p in items if "policy_id" in p}


def load_contract(path: Path) -> list[dict[str, str]]:
    """Parse the Markdown contract into clauses: ``## Clause C-01 - Title`` + body."""
    text = Path(path).read_text(encoding="utf-8")
    clauses: list[dict[str, str]] = []
    rx = re.compile(r"^##\s*Clause\s+(C-\d+)\s*[-:]\s*(.+?)\s*$", re.MULTILINE)
    matches = list(rx.finditer(text))
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        body = " ".join(text[m.end():end].split())
        clauses.append({"clause_id": m.group(1), "title": m.group(2), "text": body})
    return clauses


def parse_date(value: Any) -> Optional[date]:
    if not value:
        return None
    s = str(value).strip()
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        y, mo, d = map(int, m.groups())
    else:
        m = re.match(r"^(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})", s)
        if not m:
            return None
        d, mo, y = map(int, m.groups())
    try:
        return date(y, mo, d)
    except ValueError:
        return None


def _classify_attachment(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in IMAGE_EXT:
        return "image"
    if ext in DOCUMENT_EXT:
        return "document"
    if ext in AUDIO_EXT:
        return "audio"
    return "unsupported"


def _check_readable(path: Path) -> Optional[str]:
    try:
        size = path.stat().st_size
    except OSError as exc:
        return f"cannot read file: {exc}"
    if size == 0:
        return "file is empty"
    try:
        with open(path, "rb") as f:
            f.read(16)
    except OSError as exc:
        return f"cannot open file: {exc}"
    return None


def build_bundle(raw: dict[str, Any], policies: dict[str, dict[str, Any]], base_dir: Path) -> ClaimBundle:
    """Normalise one raw claim (either repo format) and validate it."""
    errors: list[tuple[str, str]] = []
    incident = raw.get("incident") or {}
    policy_block = raw.get("policy") if isinstance(raw.get("policy"), dict) else {}

    claim_id = str(raw.get("claim_id") or "").strip()
    if not claim_id:
        errors.append(("invalid_input", "claim_id is missing"))
        claim_id = "UNKNOWN"

    policy_id = raw.get("policy_id") or policy_block.get("policy_id")
    policy = policies.get(policy_id) if policy_id else None
    if not policy_id:
        errors.append(("invalid_input", "policy_id is missing"))
    elif policy is None:
        errors.append(("invalid_input", f"policy {policy_id} not found"))

    incident_date = parse_date(incident.get("date"))
    if incident_date is None:
        errors.append(("invalid_input", "incident date is missing or not a valid date"))

    incident_type = (incident.get("type") or "").strip() or None
    if incident_type is None:
        errors.append(("invalid_input", "incident type is missing"))

    description = str(incident.get("description") or "").strip()
    if not description:
        errors.append(("invalid_input", "incident description is missing"))

    amount = raw.get("estimated_amount_eur", incident.get("estimated_amount_eur"))
    try:
        amount_claimed = float(amount) if amount is not None else None
        if amount_claimed is not None and amount_claimed < 0:
            errors.append(("invalid_input", "claimed amount is negative"))
            amount_claimed = None
    except (TypeError, ValueError):
        errors.append(("invalid_input", f"claimed amount is not a number: {amount!r}"))
        amount_claimed = None
    if amount_claimed is None and not any("amount" in m for _, m in errors):
        errors.append(("invalid_input", "claimed amount is missing"))

    domain = str(raw.get("domain") or "auto")
    if domain != "auto":
        errors.append(("invalid_input", f"unsupported domain {domain!r} (only 'auto')"))

    attachments: list[Attachment] = []
    for item in raw.get("attachments") or []:
        rel = item.get("path") if isinstance(item, dict) else item
        if not rel:
            continue
        path = (base_dir / rel).resolve()
        kind = _classify_attachment(path)
        exists = path.is_file()
        err = None
        readable = False
        if kind == "unsupported":
            err = f"unsupported file type: {path.name}"
            errors.append(("invalid_input", err))
        elif not exists:
            err = f"attachment listed but not found: {path.name}"
            errors.append(("invalid_input", err))
        else:
            err = _check_readable(path)
            readable = err is None
            if err:
                errors.append(("low_quality", f"{path.name}: {err}"))
        attachments.append(Attachment(path=path, kind=kind, exists=exists, readable=readable, error=err))

    return ClaimBundle(
        claim_id=claim_id, raw=raw, policy_id=policy_id, policy=policy,
        incident_date=incident_date, incident_type=incident_type, description=description,
        amount_claimed=amount_claimed, domain="auto", attachments=attachments, errors=errors,
    )
