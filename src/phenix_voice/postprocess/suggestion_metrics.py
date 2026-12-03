"""Métrique de qualité des suggestions de correction (issue #23-f).

On ne mesure plus le remplissage de la grille (9/9) mais **la présence du bon
mot dans les premiers choix** — ce qui correspond à l'usage réel : l'utilisateur
regarde rarement au-delà des trois premières propositions.
"""

from __future__ import annotations

import re
import unicodedata


def normalize_answer(text: str) -> str:
    """Minuscules, accents retirés, ponctuation réduite aux espaces."""
    decomposed = unicodedata.normalize("NFD", (text or "").casefold())
    plain = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return " ".join(re.sub(r"[^\w]+", " ", plain).split())


def top_k_contains(alternatives: list[str], expected: str, k: int = 3) -> bool:
    """Vrai si `expected` figure (insensible à la casse et aux accents) dans les `k` premières suggestions."""
    needle = normalize_answer(expected)
    if not needle:
        return False
    return any(needle in normalize_answer(alt) for alt in (alternatives or [])[:k])


def quality_counts(origins: list[str] | None) -> dict[str, int]:
    """Compte les suggestions par origine (`stt-unit`, `stt-combo`, `agreement`, `symbol`)."""
    counts: dict[str, int] = {}
    for origin in origins or []:
        counts[origin] = counts.get(origin, 0) + 1
    return counts


def exclude_seen(alternatives: list[str], seen: set[str] | None) -> list[str]:
    """Écarte les hypothèses déjà proposées (cas du redit pendant une correction)."""
    already = {s.casefold() for s in (seen or set())}
    return [alt for alt in (alternatives or []) if alt.casefold() not in already]
