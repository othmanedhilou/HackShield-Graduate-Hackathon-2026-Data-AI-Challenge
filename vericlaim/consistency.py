"""Consistency check: do the form, the photos and the quote tell the same story?

Reads only the EvidenceStore. Each issue has a severity:
- ``hard``: two present documents clearly disagree (a "material contradiction");
- ``soft``: something does not fit but has an innocent explanation (wrong
  photo angle, small price difference) -> a human should look;
- ``info``: recorded for the audit trail, does not change the route.

Status: ``inconsistent`` if any hard issue, ``ambiguous`` if any soft issue,
otherwise ``consistent``.
"""

from __future__ import annotations

from datetime import date
from typing import Optional

from . import config
from .models import ConsistencyIssue, ConsistencyReport, Evidence, EvidenceStore
from .zones import compatible

# Which quote part categories make a quote relevant to each incident type.
_RELEVANT_CATEGORIES = {
    "collision": {"bodywork", "glass"},
    "mechanical_failure": {"mechanical"},
    "glass": {"glass"},
    "theft": {"bodywork", "mechanical", "glass"},
}


def _d(value: Optional[str]) -> Optional[date]:
    try:
        return date.fromisoformat(value[:10]) if value else None
    except ValueError:
        return None


def primary_quote(store: EvidenceStore) -> dict[str, Optional[Evidence]]:
    """The first quote that has an amount (prefix ev-pdf-estimate[-N])."""
    amounts = [e for e in store.evidences if e.evidence_id.startswith("ev-pdf-estimate") and e.evidence_id.endswith("-amount")]
    if not amounts:
        return {"amount": None, "date": None, "parts": None}
    prefix = amounts[0].evidence_id[: -len("-amount")]
    return {"amount": amounts[0], "date": store.get(prefix + "-date"), "parts": store.get(prefix + "-parts")}


def effective_type(store: EvidenceStore) -> Optional[str]:
    return store.attr("ev-classify-incident-type", "effective_type") or (
        store.attr("ev-form-incident-type", "declared_type")
        if store.attr("ev-classify-incident-type", "status") in (None, "agree", "unverified") else None)


def quote_relevance(store: EvidenceStore) -> Optional[bool]:
    """True/False if the quote's parts fit the declared event, None if we cannot tell."""
    parts = primary_quote(store)["parts"]
    itype = store.attr("ev-form-incident-type", "declared_type")
    if parts is None or itype not in _RELEVANT_CATEGORIES:
        return None
    cats = set(parts.attributes.get("part_categories", {}).keys())
    if not cats:
        return None
    return bool(cats & _RELEVANT_CATEGORIES[itype])


def assess(store: EvidenceStore) -> ConsistencyReport:
    issues: list[ConsistencyIssue] = []

    def add(code: str, severity: str, message: str, ids: list[str]) -> None:
        issues.append(ConsistencyIssue(code=code, severity=severity, message=message,
                                       evidence_ids=[i for i in ids if store.get(i)]))

    # 1. Declared type vs description
    status = store.attr("ev-classify-incident-type", "status")
    if status == "contradict":
        add("type_description_contradiction", "hard",
            store.get("ev-classify-incident-type").claim,
            ["ev-classify-incident-type", "ev-form-incident-type", "ev-form-description"])
    elif status == "out_of_scope":
        add("event_not_in_contract", "soft", store.get("ev-classify-incident-type").claim,
            ["ev-classify-incident-type", "ev-form-description"])
    elif status == "unknown":
        add("unknown_incident_type", "soft", store.get("ev-classify-incident-type").claim,
            ["ev-classify-incident-type", "ev-form-incident-type"])
    elif status == "unverified":
        add("type_not_confirmed_by_description", "info", store.get("ev-classify-incident-type").claim,
            ["ev-classify-incident-type"])

    incident = _d(store.attr("ev-form-incident-date", "incident_date"))
    claimed = store.attr("ev-form-claim-amount", "amount_eur")
    desc_areas = set(store.attr("ev-form-description", "areas", []) or [])
    q = primary_quote(store)

    # 2. Quote: relevance, date, amount, zone
    relevant = quote_relevance(store)
    if q["parts"] is not None and relevant is False:
        add("quote_unrelated_to_event", "soft",
            "Le devis porte sur des pieces sans rapport avec le sinistre declare ; il n'est pas utilise.",
            [q["parts"].evidence_id, "ev-form-incident-type"])
    if q["amount"] is not None and relevant is not False:
        qdate = _d(q["date"].attributes.get("quote_date")) if q["date"] else None
        if incident and qdate and qdate < incident:
            add("quote_before_incident", "hard",
                f"Le devis ({qdate}) est date avant le sinistre ({incident}).",
                [q["date"].evidence_id, "ev-form-incident-date"])
        quote_amount = q["amount"].attributes.get("amount_eur")
        if claimed is not None and quote_amount:
            ratio = claimed / quote_amount
            ids = ["ev-form-claim-amount", q["amount"].evidence_id]
            if ratio > config.FAR_ABOVE_RATIO:
                add("claimed_far_above_quote", "hard",
                    f"Montant reclame {claimed:g} EUR = {ratio:.1f} x le devis ({quote_amount:g} EUR).", ids)
            elif ratio > config.ABOVE_TOLERANCE_RATIO:
                add("claimed_above_quote", "soft",
                    f"Montant reclame {claimed:g} EUR superieur au devis ({quote_amount:g} EUR).", ids)
        q_areas = set(q["parts"].attributes.get("areas", [])) if q["parts"] else set()
        if compatible(desc_areas, q_areas) is False:
            add("quote_zone_mismatch", "hard",
                f"Zone du devis ({', '.join(sorted(q_areas))}) differente de la zone declaree ({', '.join(sorted(desc_areas))}).",
                [q["parts"].evidence_id, "ev-form-description"])

    # 3. Photos vs description (and vs quote)
    images = [e for e in store.evidences if e.source_type == "image"]
    for img in images:
        img_areas = set(img.attributes.get("areas", []))
        sev = img.attributes.get("severity")
        match = compatible(desc_areas, img_areas)
        if sev == "none" and match is True:
            add("photo_shows_no_damage_in_declared_zone", "soft",
                f"La photo de la zone declaree ({', '.join(sorted(img_areas))}) ne montre pas de dommage.",
                [img.evidence_id, "ev-form-description"])
        elif img.attributes.get("damage_visible") and match is False:
            add("photo_zone_mismatch", "soft",
                f"La photo montre un dommage ({', '.join(sorted(img_areas))}) hors de la zone declaree.",
                [img.evidence_id, "ev-form-description"])
        exif = _d(img.attributes.get("exif_datetime"))
        if exif and incident and exif < incident:
            add("photo_taken_before_incident", "hard",
                f"La photo a ete prise le {exif}, avant la date du sinistre ({incident}).",
                [img.evidence_id, "ev-form-incident-date"])
    if images and not any(i.attributes.get("damage_visible") for i in images) \
            and not any(x.code == "photo_shows_no_damage_in_declared_zone" for x in issues) \
            and any(i.attributes.get("severity") == "none" for i in images):
        add("no_photo_shows_damage", "soft", "Aucune photo ne montre de dommage.",
            [i.evidence_id for i in images])

    if not desc_areas and store.attr("ev-form-incident-type", "declared_type") == "collision":
        add("description_without_location", "info",
            "La description ne precise pas la zone endommagee.", ["ev-form-description"])

    if any(i.severity == "hard" for i in issues):
        status_out = "inconsistent"
    elif any(i.severity == "soft" for i in issues):
        status_out = "ambiguous"
    else:
        status_out = "consistent"
    return ConsistencyReport(status=status_out, issues=[f"{i.code}: {i.message}" for i in issues], details=issues)
