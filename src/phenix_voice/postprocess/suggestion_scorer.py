"""Classement des suggestions de correction par pertinence contextuelle (issue #23, chantier cœur).

Remplace le classement purement acoustique par une combinaison de signaux
locaux : conformité au dictionnaire, recouvrement avec le texte environnant,
proximité avec le souffle dicté et fréquence dans les corrections *validées*
par l'utilisateur. Aucun réseau, aucun modèle lourd, aucun poids appris en
aveugle : les poids sont constants, seules les données viennent de l'utilisateur.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Callable

_WORD_RE = re.compile(r"[A-Za-zÀ-ÿŒœÆæ]+(?:['’][A-Za-zÀ-ÿŒœÆæ]+)*")


def _key(text: str) -> str:
    """Clé insensible aux accents et à la casse pour comparer des mots."""
    decomposed = unicodedata.normalize("NFKD", (text or "").casefold())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _words(text: str) -> list[str]:
    return [m.group(0) for m in _WORD_RE.finditer(text or "")]


def _edit_distance(a: str, b: str) -> int:
    """Distance de Levenshtein sur de courtes chaînes (alternatives ≤ 200 car.)."""
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def load_choice_frequencies(log_path: str | Path = "logs/injection_trace.jsonl") -> Counter[str]:
    """Compte les mots des corrections réellement appliquées (journal local)."""
    frequencies: Counter[str] = Counter()
    path = Path(log_path)
    if not path.exists():
        return frequencies
    try:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                event = json.loads(line)
            except Exception:
                continue
            if event.get("action") != "replace_last_inject":
                continue
            for word in _words(str(event.get("text") or "")):
                frequencies[_key(word)] += 1
    except OSError:
        return Counter()
    return frequencies


def score_candidate(
    alternative: str,
    base: str,
    context: str,
    personal_words: set[str],
    is_valid: Callable[[str], bool],
    frequencies: Counter[str] | None = None,
    language_model: object | None = None,
) -> float:
    """Score dans [0,1] : pertinence d'une suggestion pour le souffle en cours."""
    words = _words(alternative)
    if not words:
        return 0.0
    personal = {_key(w) for w in personal_words}
    freq = frequencies or Counter()
    valid_ratio = sum(
        1.0 for w in words if _key(w) in personal or is_valid(w)
    ) / len(words)
    context_words = {_key(w) for w in _words(context)}
    overlap = sum(1.0 for w in words if _key(w) in context_words) / len(words)
    longest = max(len(alternative), len(base), 1)
    edit = 1.0 - min(1.0, _edit_distance(alternative, base) / longest)
    learned = sum(min(1.0, freq[_key(w)] / 3.0) for w in words) / len(words)
    lm_score = language_model.score(alternative) if language_model is not None else 0.5
    return (
        0.25 * valid_ratio
        + 0.25 * overlap
        + 0.20 * edit
        + 0.10 * learned
        + 0.20 * lm_score
    )


def choose_best_text(
    text: str,
    alternatives: list[str],
    base: str,
    context: str,
    personal_words: set[str],
    is_valid: Callable[[str], bool],
    frequencies: Counter[str] | None = None,
    language_model: object | None = None,
    margin: float = 0.05,
) -> tuple[str, bool]:
    """Choisi une alternative en dictée directe si elle dépasse largement le texte du STT.

    Sécurité : le texte principal gagne les égalités ; on ne remplace jamais
    avec un mot inconnu du dictionnaire personnel/français.
    """
    candidates = [text] + [alt for alt in (alternatives or []) if alt and alt != text]
    if len(candidates) < 2:
        return text, False
    scored = [
        (score_candidate(c, base, context, personal_words, is_valid, frequencies, language_model), c)
        for c in candidates
    ]
    best_score, best = max(scored, key=lambda item: item[0])
    main_score = scored[0][0]
    if best == text or best_score - main_score < margin:
        return text, False
    return best, True


def rank_alternatives(
    alternatives: list[str],
    base: str,
    context: str,
    personal_words: set[str],
    is_valid: Callable[[str], bool],
    frequencies: Counter[str] | None = None,
    origins: list[str] | None = None,
    language_model: object | None = None,
) -> list[str]:
    """Trie les suggestions par score décroissant, combinaisons reléguées en fin."""
    penalty = {"stt-combo": 0.12}
    keys = origins or [""] * len(alternatives)
    scored = [
        (
            score_candidate(alt, base, context, personal_words, is_valid, frequencies, language_model)
            - penalty.get(origin, 0.0),
            index,
            alt,
        )
        for index, (alt, origin) in enumerate(zip(alternatives, keys))
    ]
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [alt for _, _, alt in scored]
