"""Formes connues extraites de l'éditeur de vocabulaire Dragon.

Retour terrain 06/12 : l'utilisateur veut que Phénix « ne sort pas » du
vocabulaire qu'il utilise avec Dragon. Les formes sont lues dans
``user_data/dragon_vocab_clean.json`` (issu de ``tools/clean_dragon_vocab.py``),
jamais versionnées. Ce module est un **signal faible** : il aide à considérer
un mot comme connu, il ne supprime ni ne réécrit quoi que ce soit.
"""

from __future__ import annotations

import json
import unicodedata
from functools import lru_cache
from pathlib import Path

_CLEAN_PATH = Path("user_data/dragon_vocab_clean.json")
_RAW_PATH = Path("user_data/dragon_vocab_editor.json")


def normalize(value: str) -> str:
    """Clé insensible aux accents, à la casse et aux espaces (OCR)."""
    decomposed = unicodedata.normalize("NFKD", (value or "").casefold())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch) and not ch.isspace())


@lru_cache(maxsize=1)
def load_known_forms() -> frozenset[str]:
    """Formes écrites et orales propres, normalisées, ou ensemble vide."""
    path = _CLEAN_PATH if _CLEAN_PATH.exists() else _RAW_PATH
    if not path.exists():
        return frozenset()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return frozenset()
    forms: set[str] = set()
    for entry in data.get("entries", data.get("pairs", [])):
        if entry.get("suspect"):
            continue
        for field in ("written", "oral"):
            key = normalize(str(entry.get(field) or ""))
            if len(key) >= 2:
                forms.add(key)
    return frozenset(forms)


def is_known_word(word: str) -> bool:
    """Vrai si le mot (ou la forme groupée) figure dans le vocabulaire Dragon."""
    return normalize(word) in load_known_forms()


def unknown_words(text: str) -> list[str]:
    """Mots d'un texte absents du vocabulaire Dragon (diagnostic, sans effet)."""
    result: list[str] = []
    for chunk in (text or "").split():
        token = "".join(ch for ch in chunk if ch.isalpha())
        if len(token) >= 3 and not is_known_word(token):
            result.append(token)
    return result
