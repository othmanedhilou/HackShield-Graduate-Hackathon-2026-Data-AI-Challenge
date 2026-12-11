"""Optional YOLO11x-seg damage detector (fine-tuned on VehiDE, 640 px).

The pipeline must run without it (repo rule), so everything here degrades
gracefully: no ``ultralytics`` package, no ``models/best.pt``, or
``VERICLAIM_YOLO=0`` -> ``available()`` is False and the image agent reports
the model as unavailable instead of guessing.

YOLO is slow on CPU (~14 s per photo for the x-large model), so results are
cached on disk by the photo's SHA-256: the same photo is never analysed twice.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
from pathlib import Path
from typing import Any, Optional

from . import config

# VehiDE class -> (English name, insurance category). Category follows the
# project mapping: body damage -> collision_damage; glass and lamps -> glass.
CLASS_INFO: dict[str, tuple[str, str]] = {
    "be_den": ("broken lamp", "glass"),
    "mat_bo_phan": ("missing part", "collision_damage"),
    "mop_lom": ("dent", "collision_damage"),
    "rach": ("tear", "collision_damage"),
    "thung": ("puncture", "collision_damage"),
    "tray_son": ("scratch", "collision_damage"),
    "vo_kinh": ("broken glass", "glass"),
}
MODEL_NAME = "yolo11x-seg-vehide-640"

_lock = threading.Lock()
_model: Any = None
_load_error: Optional[str] = None


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def disabled() -> bool:
    return os.environ.get("VERICLAIM_YOLO", "1").strip().lower() in {"0", "false", "no", "off"}


def _load() -> Any:
    global _model, _load_error
    with _lock:
        if _model is not None or _load_error is not None:
            return _model
        if not config.YOLO_WEIGHTS.is_file():
            _load_error = f"weights not found at {config.YOLO_WEIGHTS}"
            return None
        try:
            from ultralytics import YOLO
            _model = YOLO(str(config.YOLO_WEIGHTS))
        except Exception as exc:  # package missing or incompatible
            _load_error = f"cannot load YOLO: {exc.__class__.__name__}: {exc}"
        return _model


def available() -> bool:
    return not disabled() and _load() is not None


def unavailable_reason() -> str:
    if disabled():
        return "vision model disabled (VERICLAIM_YOLO=0)"
    _load()
    return _load_error or ""


def detect(path: Path) -> Optional[dict[str, Any]]:
    """Run (or read from cache) damage detection on one photo. None if unavailable."""
    if disabled():  # "no model" must really mean no model: never fall back to cached results
        return None
    digest = sha256_file(path)
    cache_file = config.YOLO_CACHE_DIR / f"{digest}.json"
    if cache_file.is_file():
        try:
            return json.loads(cache_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pass
    model = _load() if not disabled() else None
    if model is None:
        return None
    result = model.predict(str(path), imgsz=config.YOLO_IMGSZ, conf=config.YOLO_CONF,
                           device="cpu", verbose=False)[0]
    h, w = result.orig_shape
    detections = []
    mask_area = 0.0
    masks = result.masks.data.cpu().numpy() if result.masks is not None else None
    for i, box in enumerate(result.boxes):
        cls_name = result.names[int(box.cls)]
        english, category = CLASS_INFO.get(cls_name, (cls_name, "unknown"))
        area = float(masks[i].mean()) if masks is not None and i < len(masks) else 0.0
        mask_area += area
        detections.append({
            "class": cls_name, "label": english, "category": category,
            "confidence": round(float(box.conf), 3),
            "box_xyxy": [round(float(v), 1) for v in box.xyxy[0].tolist()],
            "mask_area_fraction": round(area, 4),
        })
    out = {"model": MODEL_NAME, "image_size": [w, h], "detections": detections,
           "total_mask_area_fraction": round(min(mask_area, 1.0), 4)}
    try:
        config.YOLO_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        cache_file.write_text(json.dumps(out), encoding="utf-8")
    except OSError:
        pass
    return out


def severity_from_area(fraction: float, n_detections: int) -> str:
    if n_detections == 0:
        return "none"
    if fraction < config.SEVERITY_MINOR_MAX:
        return "minor"
    if fraction < config.SEVERITY_MODERATE_MAX:
        return "moderate"
    return "severe"
