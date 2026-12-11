"""Image agent: what do the photos show?

Two modes:
- **SVG test images** (the official synthetic cases are drawings with text):
  the agent reads the caption, title and description text inside the SVG.
- **Real photos** (jpg/png/webp): quality checks, EXIF date, a perceptual hash
  (to spot the same photo reused in another claim) and, if available, the
  fine-tuned YOLO model for damage type and severity.

A photo YOLO cannot read is never turned into "no damage": the model being
unavailable is reported as ``extraction_failed`` and the claim goes to a human.
"""

from __future__ import annotations

import html
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from .. import config, vision
from ..ingest import Attachment
from ..lexicon import DAMAGE_WORDS, NO_DAMAGE_PHRASES
from ..models import Evidence
from ..text_norm import find_keywords, normalize
from ..zones import extract_areas

_SVG_TEXT = re.compile(r"<(title|desc|text)\b[^>]*>(.*?)</\1>", re.IGNORECASE | re.DOTALL)
_TAG = re.compile(r"<[^>]+>")


def _slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", Path(name).stem.lower()).strip("-")
    return s or "photo"


def _svg_caption(path: Path) -> str:
    raw = path.read_text(encoding="utf-8", errors="replace")
    parts = [html.unescape(_TAG.sub(" ", m.group(2))) for m in _SVG_TEXT.finditer(raw)]
    return " ".join(" ".join(p.split()) for p in parts if p.strip())


def _analyse_svg(att: Attachment, evidence_id: str) -> tuple[Optional[Evidence], list[tuple[str, str, str]]]:
    caption = _svg_caption(att.path)
    if not caption:
        return None, [("extraction_failed", f"{att.name}: SVG has no readable caption", "")]
    norm = normalize(caption)
    no_damage = find_keywords(norm, NO_DAMAGE_PHRASES)
    damage = find_keywords(norm, DAMAGE_WORDS)
    areas = sorted(extract_areas(caption))
    if no_damage:
        severity, conf = "none", 0.86
        text = f"L'image ({', '.join(areas) or 'zone non precisee'}) ne montre pas de dommage notable."
    elif damage:
        severity, conf = "moderate", 0.9
        text = f"L'image montre un dommage sur la zone : {', '.join(areas) or 'non precisee'}."
    else:
        severity, conf = "unknown", 0.4
        text = "La legende de l'image ne permet pas de dire si un dommage est visible."
    return Evidence(
        evidence_id=evidence_id, source_type="image", source_ref=f"{att.name}#caption",
        claim=text, confidence=conf,
        attributes={
            "mode": "svg-caption", "caption": caption, "areas": areas, "severity": severity,
            "damage_visible": severity not in ("none", "unknown"), "damage_categories": [],
            "hash_type": "sha256", "hash": vision.sha256_file(att.path), "exif_datetime": None,
        },
    ), []


def _exif_datetime(img: Any) -> Optional[str]:
    try:
        exif = img.getexif()
    except Exception:
        return None
    if not exif:
        return None
    value = None
    try:
        value = exif.get_ifd(0x8769).get(0x9003)  # DateTimeOriginal
    except Exception:
        value = None
    value = value or exif.get(0x0132)  # DateTime
    if not value:
        return None
    try:
        return datetime.strptime(str(value).strip(), "%Y:%m:%d %H:%M:%S").isoformat()
    except ValueError:
        return None


def _analyse_raster(att: Attachment, evidence_id: str) -> tuple[Optional[Evidence], list[tuple[str, str, str]]]:
    from PIL import Image, ImageFilter, ImageStat
    import imagehash

    errors: list[tuple[str, str, str]] = []
    try:
        with Image.open(att.path) as im:
            im.verify()
        with Image.open(att.path) as im:
            im.load()
            width, height = im.size
            exif_dt = _exif_datetime(im)
            rgb = im.convert("RGB")
    except Exception as exc:
        return None, [("low_quality", f"{att.name}: image cannot be decoded ({exc.__class__.__name__})", "")]

    phash = str(imagehash.phash(rgb))
    gray = rgb.convert("L")
    sharpness = ImageStat.Stat(gray.filter(ImageFilter.FIND_EDGES)).var[0]
    quality_flags = []
    if min(width, height) < config.MIN_IMAGE_SIDE_PX:
        quality_flags.append("too_small")
    if sharpness < 20:
        quality_flags.append("blurry")
    if quality_flags:
        errors.append(("low_quality", f"{att.name}: {', '.join(quality_flags)}", evidence_id))

    attributes: dict[str, Any] = {
        "mode": "photo", "width": width, "height": height, "sharpness": round(sharpness, 1),
        "quality_flags": quality_flags, "hash_type": "phash", "hash": phash,
        "sha256": vision.sha256_file(att.path), "exif_datetime": exif_dt, "areas": [],
    }
    det = vision.detect(att.path)
    if det is None:
        reason = vision.unavailable_reason() or "vision model unavailable"
        errors.append(("extraction_failed", f"{att.name}: {reason}", evidence_id))
        attributes.update({"severity": "unknown", "damage_visible": None, "damage_categories": [],
                           "model": None})
        return Evidence(
            evidence_id=evidence_id, source_type="image", source_ref=f"{att.name}",
            claim="Photo recue mais non analysee (modele de vision indisponible).",
            confidence=0.0, attributes=attributes,
        ), errors

    dets = det["detections"]
    severity = vision.severity_from_area(det["total_mask_area_fraction"], len(dets))
    labels = sorted({d["label"] for d in dets})
    categories = sorted({d["category"] for d in dets})
    best = max((d["confidence"] for d in dets), default=0.0)
    if dets:
        text = f"Le modele de vision detecte : {', '.join(labels)} (gravite {severity})."
        conf = best
    else:
        text = "Le modele de vision ne detecte aucun dommage sur cette photo."
        conf = 0.5  # absence of detection is weak evidence (the model may miss damage)
    if quality_flags:
        conf = min(conf, 0.45)
    attributes.update({"severity": severity, "damage_visible": bool(dets), "damage_labels": labels,
                       "damage_categories": categories, "detections": dets, "model": det["model"],
                       "total_mask_area_fraction": det["total_mask_area_fraction"]})
    return Evidence(evidence_id=evidence_id, source_type="image", source_ref=f"{att.name}#yolo",
                    claim=text, confidence=round(conf, 3), attributes=attributes), errors


def run(attachments: list[Attachment]) -> tuple[list[Evidence], list[tuple[str, str, str]]]:
    evidences: list[Evidence] = []
    errors: list[tuple[str, str, str]] = []
    used: set[str] = set()
    for att in attachments:
        base = f"ev-image-{_slug(att.name)}"
        evidence_id, n = base, 2
        while evidence_id in used:
            evidence_id, n = f"{base}-{n}", n + 1
        used.add(evidence_id)
        if att.path.suffix.lower() == ".svg":
            ev, errs = _analyse_svg(att, evidence_id)
        else:
            ev, errs = _analyse_raster(att, evidence_id)
        errors.extend(errs)
        if ev is not None:
            evidences.append(ev)
    return evidences, errors

