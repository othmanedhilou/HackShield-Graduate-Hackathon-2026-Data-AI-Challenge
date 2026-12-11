"""Text normalisation and keyword matching for French, English, Arabic and Darija.

Claims are written by real customers: accents, typos, Arabic script, Darija in
Latin letters. Before matching keywords we normalise the text the same way for
the text and the keywords, so "Portière", "portiere" and "PORTIERE" all match.

Keyword syntax (see ``lexicon.py``):
- ``"choc*"``   prefix match: choc, chocs, choque...
- ``"pare chocs"`` multi-word phrase (punctuation and hyphens become spaces)
- Arabic keywords match as substrings, because Arabic attaches prefixes such as
  "ال" or "و" directly to the word.
"""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache
from typing import Iterable

_AR_DIACRITICS = re.compile(r"[ؐ-ًؚ-ٰٟۖ-ۭـ]")
_ARABIC_CHARS = re.compile(r"[؀-ۿ]")
_NON_WORD = re.compile(r"[^\w]+", re.UNICODE)


def normalize(text: str | None) -> str:
    """Lowercase, strip accents and Arabic diacritics, unify letter variants, collapse spaces."""
    if not text:
        return ""
    t = unicodedata.normalize("NFKC", str(text))
    t = _AR_DIACRITICS.sub("", t)
    for src, dst in (("أ", "ا"), ("إ", "ا"), ("آ", "ا"), ("ة", "ه"), ("ى", "ي")):
        t = t.replace(src, dst)
    t = unicodedata.normalize("NFKD", t)
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = t.lower().replace("_", " ")
    t = _NON_WORD.sub(" ", t)
    return " ".join(t.split())


def has_arabic(text: str) -> bool:
    return bool(_ARABIC_CHARS.search(text))


@lru_cache(maxsize=4096)
def _pattern(keyword: str) -> re.Pattern[str] | None:
    prefix = keyword.endswith("*")
    kw = normalize(keyword.rstrip("*"))
    if not kw:
        return None
    if has_arabic(kw):
        return re.compile(re.escape(kw))
    tail = r"\w*" if prefix else ""
    return re.compile(r"(?<!\w)" + re.escape(kw) + tail + r"(?!\w)")


def find_keywords(normalized_text: str, keywords: Iterable[str]) -> list[str]:
    """Return the keywords (as written in the lexicon) found in an already-normalised text."""
    found: list[str] = []
    for kw in keywords:
        pat = _pattern(kw)
        if pat is not None and pat.search(normalized_text) and kw not in found:
            found.append(kw)
    return found


def strip_patterns(normalized_text: str, patterns: Iterable[str]) -> tuple[str, list[str]]:
    """Remove regex patterns (e.g. negations like "sans choc") and return what was removed."""
    removed: list[str] = []
    out = normalized_text
    for p in patterns:
        rx = re.compile(p)
        for m in rx.finditer(out):
            removed.append(m.group(0))
        out = rx.sub(" ", out)
    return " ".join(out.split()), removed


def flatten(lexicon_entry: dict[str, list[str]]) -> list[str]:
    """Merge the language lists of one lexicon entry (en, fr, ar, darija...)."""
    words: list[str] = []
    for lang_words in lexicon_entry.values():
        words.extend(lang_words)
    return words
