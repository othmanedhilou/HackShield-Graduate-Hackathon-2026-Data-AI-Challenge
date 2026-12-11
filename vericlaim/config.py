"""Every tunable number of VeriClaim in one place.

Keeping thresholds and weights here (instead of scattered in the code) makes
them easy to review, justify in the report, and tune on the dev set only.
"""

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = REPO_ROOT / "data"
SYNTHETIC_DIR = DATA_DIR / "synthetic-dataset"
DEFAULT_CLAIMS = SYNTHETIC_DIR / "claims.json"
DEFAULT_POLICIES = SYNTHETIC_DIR / "policies.json"
DEFAULT_CONTRACT = SYNTHETIC_DIR / "contracts" / "auto-policy-synthetic.md"
DEFAULT_EXPECTED = SYNTHETIC_DIR / "expected-results.json"
SCHEMA_PATH = REPO_ROOT / "contracts" / "evidence-store.schema.json"
MODELS_DIR = REPO_ROOT / "models"
YOLO_WEIGHTS = MODELS_DIR / "best.pt"
YOLO_CACHE_DIR = MODELS_DIR / "cache"
RESULTS_DIR = REPO_ROOT / "results"

# --- Fraud score: weighted, explainable rules (no trained model) -------------
# Hand-set weights. With real labelled claims these would be learned
# (e.g. logistic regression); with 4 labelled cases any learned model would
# only memorise them.
FRAUD_WEIGHTS = {
    "quote_before_incident": 0.4,       # hard: repair quote dated before the accident
    "claimed_far_above_quote": 0.4,     # hard: amount claimed far above the quote total
    "quote_zone_mismatch": 0.4,         # hard: description and quote name different car areas
    "duplicate_photo": 0.3,             # medium: same photo already used in an earlier claim
    "photo_taken_before_incident": 0.3, # medium: photo EXIF date earlier than the accident
    "vague_description": 0.1,           # soft: "alleged", "overnight", no details
    "recent_policy": 0.1,               # soft: accident shortly after the policy started
}
FRAUD_REVIEW_THRESHOLD = 0.5   # score >= threshold -> fraud_review
FRAUD_MEDIUM_THRESHOLD = 0.3   # 0.3 <= score < 0.5 -> medium risk (recorded, no route change)

# --- Consistency thresholds ---------------------------------------------------
FAR_ABOVE_RATIO = 1.5          # claimed > 1.5 x quote  -> hard contradiction (fraud signal)
ABOVE_TOLERANCE_RATIO = 1.05   # claimed > 1.05 x quote -> soft issue (human review)
RECENT_POLICY_DAYS = 183       # accident within ~6 months of policy start

# --- Confidence floors ----------------------------------------------------------
MIN_IMAGE_CONFIDENCE = 0.5     # image evidence below this cannot support an automatic decision
MIN_AMOUNT_CONFIDENCE = 0.8    # quote amount extracted with a weaker pattern -> human review

# --- Vision model (optional) ------------------------------------------------------
YOLO_CONF = 0.25
YOLO_IMGSZ = 640
DUPLICATE_PHASH_DISTANCE = 6   # perceptual-hash Hamming distance for "same photo"
SEVERITY_MINOR_MAX = 0.02      # total damage mask area / image area
SEVERITY_MODERATE_MAX = 0.08
MIN_IMAGE_SIDE_PX = 200        # smaller photos are flagged low_quality
