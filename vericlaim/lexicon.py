"""Keyword lists used by the classification, vague-description and zone checks.

Each entry is split by language. The ``darija`` lists were written by a native
speaker (the project owner) from real customer wording, not invented by the
code author. "depannage" (tow truck) was given too but is left out of the type
lists on purpose: a tow follows collisions as well as breakdowns. Keywords follow the syntax described in
``text_norm.py`` (``*`` = prefix match).
"""

# ---------------------------------------------------------------------------
# Incident types (must match the "type" values used in claims)
# ---------------------------------------------------------------------------
INCIDENT_TYPES: dict[str, dict[str, list[str]]] = {
    "collision": {
        "en": ["impact*", "collision*", "collid*", "crash*", "hit", "struck", "bump*",
               "rear ended", "scrape*", "scraped", "accident*", "ran into", "backed into"],
        "fr": ["choc*", "collision*", "accroch*", "percut*", "heurt*", "tamponn*", "embout*",
               "carambolage*", "accident*", "rentre dedans", "rentre dans", "rentree dans"],
        "ar": ["اصطدام", "تصادم", "صدم", "حادث"],
        "darija": ["drb*", "ضرب", "tsadem*", "jer*", "mjrou7a", "مجروحة", "جر",
                   "de4to", "daghet", "m3fsa", "معفسة", "ضاغطة",
                   "thers", "tharres", "therres", "tehres", "تهرس", "t9b", "tar"],
    },
    "mechanical_failure": {
        "en": ["engine failure", "breakdown", "broke down", "broken down", "mechanical*", "engine",
               "gearbox", "transmission", "overheat*", "clutch", "battery", "timing belt"],
        "fr": ["panne*", "moteur", "mecanique*", "boite de vitesse*", "embrayage", "surchauffe",
               "casse moteur", "courroie", "batterie", "joint de culasse"],
        "ar": ["عطل", "محرك", "ميكانيك"],
        "darija": ["lmotor", "sektat", "ta7t en panne", "طاحت اون بان", "tcoula",
                   "skhoniya", "kharj dokhan", "خارج من الدخان"],
    },
    "theft": {
        "en": ["stolen", "theft", "steal*", "break in", "broke into", "broken into"],
        "fr": ["vol", "vole", "volee", "voles", "cambriol*", "effraction"],
        "ar": ["سرق"],
        "darija": ["tchfer", "تشفر", "chefrou", "شفروا", "sar9ou", "سرقوا"],
    },
    "glass": {
        "en": ["windshield", "windscreen", "glass", "window"],
        "fr": ["pare brise", "vitre*", "glace", "lunette arriere"],
        "ar": ["زجاج"],
        "darija": ["che99a9at", "شققات", "tche99a9at", "تشققات"],
    },
}

# Events the synthetic contract does not address at all -> no clause clearly fits.
OUT_OF_SCOPE_EVENTS: dict[str, dict[str, list[str]]] = {
    "fire": {"en": ["fire", "burn*", "burnt"], "fr": ["incendi*", "en feu", "pris feu", "brul*"],
             "ar": ["حريق", "احترق"], "darija": ["t7r9at", "اتحرقات", "محروقة", "ch3lat l3afya", "شعلات العافية"]},
    "flood": {"en": ["flood*"], "fr": ["inond*", "crue"], "ar": ["فيضان"], "darija": []},
    "hail": {"en": ["hail*"], "fr": ["grele*"], "ar": [], "darija": []},
    "vandalism": {"en": ["vandal*"], "fr": ["vandal*"], "ar": ["تخريب"], "darija": []},
}

# Negations removed before matching, so "Engine failure without a collision"
# is not read as a collision. Regexes run on normalised text.
NEGATION_PATTERNS: list[str] = [
    r"\bwithout (a |an |any )?(collision|impact|crash|accident|shock)s?\b",
    r"\bno (collision|impact|crash|accident)s?\b",
    r"\bnot (involved in )?(a |an )?(collision|crash|accident)s?\b",
    r"\bsans (aucun |aucune )?(choc|collision|accident|impact|accrochage)s?\b",
    r"\bpas de (choc|collision|accident|accrochage)s?\b",
    r"\baucun (choc|accident|accrochage)s?\b",
    r"(بدون|دون) (اي )?(اصطدام|حادث|تصادم)",
]

# Signs of a vague or hedged description (soft fraud signal only).
VAGUE_MARKERS: dict[str, list[str]] = {
    "en": ["alleged*", "overnight", "somehow", "unknown", "not sure", "no idea", "apparently",
           "supposed*", "mysterious*", "i think", "i guess"],
    "fr": ["pretendu*", "suppose*", "apparemment", "pendant la nuit", "dans la nuit",
           "je ne sais pas", "je sais pas", "inconnu*", "bizarrement", "mysterieu*", "je crois"],
    "ar": ["مجهول", "لا اعرف"],
    "darija": ["ymken", "يمكن", "w9ila", "وقيل", "ma3reftch", "ماعرفتش", "l9it", "لقيت"],
}

# ---------------------------------------------------------------------------
# Damage wording in image captions (SVG test images)
# ---------------------------------------------------------------------------
NO_DAMAGE_PHRASES: list[str] = [
    "aucun dommage", "sans dommage", "pas de dommage", "aucun degat", "sans degat", "intact*",
    "no damage", "no visible damage", "undamaged", "not damaged",
]
DAMAGE_WORDS: list[str] = [
    "dommage*", "degat*", "zone rouge", "choc*", "rayure*", "raye*", "bosse*", "enfonc*", "casse*",
    "fissur*", "damage*", "dent*", "scratch*", "broken", "crack*",
]

# ---------------------------------------------------------------------------
# Repair-quote part categories (used to check the quote fits the declared event)
# ---------------------------------------------------------------------------
BODYWORK_PARTS: list[str] = [
    "portiere*", "porte*", "aile*", "pare chocs", "pare choc", "parechoc*", "bouclier*", "capot*",
    "coffre*", "hayon*", "retroviseur*", "pare brise", "phare*", "optique*", "feu arriere",
    "feux arriere", "bas de caisse", "carrosserie*", "peinture*", "tolerie*", "jante*", "calandre*",
    "door*", "fender*", "wing", "bumper*", "hood", "bonnet", "trunk", "tailgate", "mirror*",
    "windshield", "windscreen", "headlight*", "taillight*", "paint*", "bodywork", "panel*", "rim*",
]
MECHANICAL_PARTS: list[str] = [
    "moteur*", "boite de vitesse*", "embrayage*", "courroie*", "turbo*", "injecteur*", "culasse*",
    "vidange*", "alternateur*", "demarreur*", "radiateur*", "pompe*",
    "engine*", "gearbox*", "clutch*", "timing belt", "injector*", "alternator*", "starter*",
    "radiator*", "pump*",
]
GLASS_PARTS: list[str] = ["pare brise", "vitre*", "lunette arriere", "windshield", "windscreen",
                          "glass", "window*"]
