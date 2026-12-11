"""Where on the car is the damage? Turns free text into a set of areas.

Areas: ``front``, ``rear``, ``left``, ``right``, ``side`` (left or right, not said),
``top`` and ``engine`` (mechanical, not bodywork).

Car parts are read first, with their qualifiers: in "portiere avant gauche"
(front-left door) the word "avant" describes the door, not the front of the
car, so the result is ``{"left"}`` and not ``{"front", "left"}``.
"""

from __future__ import annotations

import re

from .text_norm import normalize

_FRONT = r"(?:avant|front)"
_REAR = r"(?:arriere|rear|back)"
_LR = r"(?:gauche|droite?|left|right)"

# (regex on normalised text, areas). Qualifiers inside the match are consumed.
_PART_RULES: list[tuple[str, set[str]]] = [
    (rf"\b(?:pare chocs?|parechocs?|bouclier|bumper)s?\s+{_FRONT}\b", {"front"}),
    (rf"\b(?:pare chocs?|parechocs?|bouclier|bumper)s?\s+{_REAR}\b", {"rear"}),
    (rf"\b{_FRONT}\s+(?:bumper|pare chocs?)\b", {"front"}),
    (rf"\b{_REAR}\s+(?:bumper|pare chocs?)\b", {"rear"}),
    (rf"\b(?:portieres?|portes?|doors?|ailes?|fenders?|wings?|retroviseurs?|mirrors?|bas de caisse|jantes?|rims?|wheels?|roues?)"
     rf"(?:\s+{_FRONT}|\s+{_REAR})?(?:\s+{_LR})?\b", {"side"}),
    (rf"\b(?:{_FRONT}|{_REAR})\s+(?:{_LR}\s+)?(?:doors?|fenders?|wheels?)\b", {"side"}),
    (r"\b(?:capot|hood|bonnet|pare brise|windshield|windscreen|calandre|grille|phares?|headlights?)\b", {"front"}),
    (rf"\b(?:feux?\s+{_REAR}|taillights?|coffre|trunk|hayon|tailgate|lunette arriere)\b", {"rear"}),
    (r"\b(?:toit|roof|pavillon)\b", {"top"}),
    (r"\b(?:moteur|engine|boite de vitesses?|gearbox|embrayage|clutch)\b", {"engine"}),
    (r"(?:باب|المراه)", {"side"}),
    (r"(?:غطاء المحرك|الزجاج الامامي)", {"front"}),
    (r"(?:الصندوق الخلفي)", {"rear"}),
    (r"(?:المحرك|محرك)", {"engine"}),
]

_GENERAL_RULES: list[tuple[str, set[str]]] = [
    (r"\b(?:lateral\w*|side|cote|flanc)\b", {"side"}),
    (r"\b(?:avant|front\w*|devant|de face|head on)\b", {"front"}),
    (r"\b(?:arriere|rear|back|derriere|rear ended)\b", {"rear"}),
    (r"(?:امام|الامامي)", {"front"}),
    (r"(?:خلف|الخلفي)", {"rear"}),
    (r"(?:جانب|الجانبي)", {"side"}),
]

_LEFT = r"\b(?:gauche|left)\b|(?:يسار|اليسرى|الايسر)"
_RIGHT = r"\b(?:droite?|right)\b|(?:يمين|اليمنى|الايمن)"


def extract_areas(text: str | None) -> set[str]:
    """Return the set of car areas mentioned in a text (empty set if none)."""
    t = normalize(text)
    if not t:
        return set()
    areas: set[str] = set()
    has_left = bool(re.search(_LEFT, t))
    has_right = bool(re.search(_RIGHT, t))

    remaining = t
    for pattern, part_areas in _PART_RULES:
        rx = re.compile(pattern)
        if rx.search(remaining):
            areas |= part_areas
            remaining = rx.sub(" ", remaining)
    for pattern, gen_areas in _GENERAL_RULES:
        if re.search(pattern, remaining):
            areas |= gen_areas

    if "side" in areas and (has_left or has_right):
        areas.discard("side")
        if has_left:
            areas.add("left")
        if has_right:
            areas.add("right")
    elif has_left or has_right:
        # "rayure a gauche" with no part named: still a side area
        if has_left:
            areas.add("left")
        if has_right:
            areas.add("right")
    return areas


def _expand(areas: set[str]) -> set[str]:
    out = set(areas)
    if "side" in out:
        out |= {"left", "right"}
    if out & {"left", "right"}:
        out.add("side")
    return out


def compatible(a: set[str], b: set[str]) -> bool | None:
    """True if two area sets overlap, False if they clearly differ, None if unknown."""
    if not a or not b:
        return None
    return bool(_expand(a) & _expand(b))
