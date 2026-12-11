"""Document agent: reads repair quotes (.txt or text PDF) line by line.

Extracts the total amount (preferring the tax-included total, TTC), the quote
date, the damaged zone / parts, and the line items when present. Every field
becomes its own evidence so the arbiter can cite exactly what it used.

A scanned PDF has no text layer: that is reported as ``extraction_failed``
(OCR is a listed future improvement), never guessed.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

from ..ingest import Attachment, parse_date
from ..lexicon import BODYWORK_PARTS, GLASS_PARTS, MECHANICAL_PARTS
from ..models import Evidence
from ..text_norm import find_keywords, normalize
from ..zones import extract_areas

# Ordered from most to least reliable label. (regex, label, confidence)
_TOTAL_PATTERNS: list[tuple[str, str, float]] = [
    (r"(?:montant\s+)?total\s+t\.?t\.?c\.?\s*[:=]?\s*([\d][\d \t.,  ]*)", "total TTC", 0.99),
    (r"net\s+a\s+payer\s*[:=]?\s*([\d][\d \t.,  ]*)", "net a payer", 0.97),
    (r"total\s+(?:incl\.?|including)\s+(?:vat|tax)\s*[:=]?\s*([\d][\d \t.,  ]*)", "total incl. VAT", 0.97),
    (r"(?:montant\s+total|total\s+amount|grand\s+total)\s*[:=]?\s*([\d][\d \t.,  ]*)", "total", 0.9),
    (r"\btotal\b\s*[:=]?\s*([\d][\d \t.,  ]*)", "total (unlabelled)", 0.75),
]
_DATE_PATTERNS: list[tuple[str, float]] = [
    (r"date\s+(?:du\s+)?devis\s*[:=]?\s*([0-9]{1,4}[/.\-][0-9]{1,2}[/.\-][0-9]{1,4})", 0.99),
    (r"(?:quote|estimate)\s+date\s*[:=]?\s*([0-9]{1,4}[/.\-][0-9]{1,2}[/.\-][0-9]{1,4})", 0.99),
    (r"\bdate\s*[:=]?\s*([0-9]{1,4}[/.\-][0-9]{1,2}[/.\-][0-9]{1,4})", 0.9),
    (r"\b(?:le|du)\s+([0-9]{1,2}/[0-9]{1,2}/[0-9]{4})", 0.8),
]
_CURRENCY = re.compile(r"(eur|€|mad|dh|dirhams?)", re.IGNORECASE)
_LINE_ITEM = re.compile(r"^(?P<label>[A-Za-zÀ-ÿ][^\d\n]{2,80}?)\s+(?P<amount>\d[\d \t.,  ]*\d)\s*(?:eur|€)?\s*$",
                        re.IGNORECASE)


def parse_amount(raw: str) -> Optional[float]:
    """Parse '1850', '1 850,00', '1.850,00' or '1,850.00' into a float."""
    s = re.sub(r"[\s  ]", "", raw).strip(".,")
    if not s:
        return None
    if "," in s and "." in s:
        dec = "," if s.rfind(",") > s.rfind(".") else "."
        s = s.replace("." if dec == "," else ",", "").replace(dec, ".")
    elif "," in s:
        head, _, tail = s.rpartition(",")
        s = head.replace(",", "") + ("." + tail if len(tail) in (1, 2) else tail)
    elif s.count(".") > 1 or (s.count(".") == 1 and len(s.rpartition(".")[2]) == 3):
        s = s.replace(".", "")
    try:
        return float(s)
    except ValueError:
        return None


def read_text(path: Path) -> tuple[str, Optional[str]]:
    """Return (text, error). Text PDFs use pypdf; .txt files are read as UTF-8."""
    if path.suffix.lower() == ".pdf":
        try:
            from pypdf import PdfReader
            reader = PdfReader(str(path))
            text = "\n".join((page.extract_text() or "") for page in reader.pages)
        except Exception as exc:  # corrupt PDF
            return "", f"PDF unreadable: {exc.__class__.__name__}"
        if not text.strip():
            return "", "PDF has no text layer (scanned document, OCR not available)"
        return text, None
    try:
        return path.read_text(encoding="utf-8"), None
    except UnicodeDecodeError:
        return path.read_text(encoding="latin-1"), None


def _find_total(text: str) -> tuple[Optional[float], str, float, str]:
    lowered = text.lower()
    for pattern, label, conf in _TOTAL_PATTERNS:
        matches = list(re.finditer(pattern, lowered))
        if matches:
            m = matches[-1]  # totals are usually at the bottom
            value = parse_amount(m.group(1))
            if value is not None:
                line_end = lowered.find("\n", m.end())
                tail = lowered[m.end(): line_end if line_end != -1 else len(lowered)]
                cur = _CURRENCY.search(m.group(0) + tail)
                currency = (cur.group(1).upper().replace("€", "EUR") if cur else "EUR")
                return value, label, conf, currency
    return None, "", 0.0, "EUR"


def _find_date(text: str) -> tuple[Optional[str], float]:
    lowered = text.lower()
    for pattern, conf in _DATE_PATTERNS:
        m = re.search(pattern, lowered)
        if m:
            d = parse_date(m.group(1))
            if d:
                return d.isoformat(), conf
    return None, 0.0


def _find_zone_text(text: str) -> str:
    m = re.search(r"^\s*(?:zone|zones|parties? endommagees?|damaged area)\s*[:=]\s*(.+)$", text,
                  re.IGNORECASE | re.MULTILINE)
    return m.group(1).strip() if m else ""


def _line_items(text: str) -> list[dict]:
    items = []
    for line in text.splitlines():
        line = line.strip()
        low = line.lower()
        if not line or "total" in low or "tva" in low or "vat" in low or "date" in low:
            continue
        m = _LINE_ITEM.match(line)
        if m:
            amount = parse_amount(m.group("amount"))
            if amount is not None:
                items.append({"label": m.group("label").strip(" .:-"), "amount_eur": amount})
    return items


def run(attachments: list[Attachment]) -> tuple[list[Evidence], list[tuple[str, str, str]]]:
    """Return (evidences, errors) for all document attachments.

    errors are (state, message, evidence_id_or_empty).
    """
    evidences: list[Evidence] = []
    errors: list[tuple[str, str, str]] = []
    for idx, att in enumerate(attachments):
        prefix = "ev-pdf-estimate" if idx == 0 else f"ev-pdf-estimate-{idx + 1}"
        text, err = read_text(att.path)
        if err:
            errors.append(("extraction_failed", f"{att.name}: {err}", ""))
            continue
        amount, label, a_conf, currency = _find_total(text)
        quote_date, d_conf = _find_date(text)
        zone_text = _find_zone_text(text)
        items = _line_items(text)
        parts_source = " ".join([zone_text] + [i["label"] for i in items]) or text
        norm_parts = normalize(parts_source)
        categories = {
            "bodywork": find_keywords(norm_parts, BODYWORK_PARTS),
            "mechanical": find_keywords(norm_parts, MECHANICAL_PARTS),
            "glass": find_keywords(norm_parts, GLASS_PARTS),
        }
        areas = sorted(extract_areas(parts_source))
        ref = m.group(1) if (m := re.search(r"r[ée]f[ée]rence\s*[:=]\s*(\S+)", text, re.IGNORECASE)) else None

        if amount is not None:
            evidences.append(Evidence(
                evidence_id=f"{prefix}-amount", source_type="pdf", source_ref=f"{att.name}#{label}",
                claim=f"Le devis de reparation indique un montant de {amount:g} {currency} ({label}).",
                confidence=a_conf,
                attributes={"amount_eur": amount, "currency": currency, "label": label, "reference": ref},
            ))
        else:
            errors.append(("extraction_failed", f"{att.name}: total amount not found", ""))
        if quote_date:
            evidences.append(Evidence(
                evidence_id=f"{prefix}-date", source_type="pdf", source_ref=f"{att.name}#date",
                claim=f"Le devis est date du {quote_date}.", confidence=d_conf,
                attributes={"quote_date": quote_date},
            ))
        else:
            errors.append(("extraction_failed", f"{att.name}: quote date not found", ""))
        evidences.append(Evidence(
            evidence_id=f"{prefix}-parts", source_type="pdf", source_ref=f"{att.name}#zone",
            claim=(f"Le devis porte sur : {zone_text}." if zone_text
                   else f"Le devis liste {len(items)} ligne(s) de travaux."),
            confidence=0.95 if (zone_text or items) else 0.5,
            attributes={"zone_text": zone_text, "areas": areas, "line_items": items,
                        "part_categories": {k: v for k, v in categories.items() if v}},
        ))
    return evidences, errors
