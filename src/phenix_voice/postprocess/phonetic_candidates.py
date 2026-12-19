"""Candidats phonétiques et prior de fréquence — prototype local (issue #39).

Un souffle peut être phonétiquement ambigu : « dix verses » et « diverses »
ont la même clé phonétique approximative une fois les finales muettes et le
/s/ de liaison éliminés. L'audio ne peut plus trancher ; seule la langue peut
le faire. Ce module ne devine rien à partir du réseau :

- les fréquences viennent de Lexique383 (CC BY-SA 4.0, ressource versionnée) ;
- les formes proposées sont des mots réels du lexique versionné ;
- un candidat n'est retenu que si sa clé phonétique est très proche de celle
  du texte entendu **et** si sa fréquence est nettement supérieure.

Rien n'est appliqué aveuglément : les garde-fous de `suggestion_scorer`
(mots-outils, chiffres, e-mails, casse) sont réutilisés. Prototype opt-in, à
valider sur le terrain avant activation dans le pipeline de dictée.
"""

from __future__ import annotations

import math
import re
from functools import lru_cache
from pathlib import Path

from phenix_voice.postprocess.homophones import is_real_word, rough_phone_key
from phenix_voice.postprocess.suggestion_scorer import _has_protected_change

_RESOURCES = Path(__file__).resolve().parent.parent / "resources"
_WORD_RE = re.compile(r"[A-Za-zÀ-ÿŒœÆæ]+(?:['’][A-Za-zÀ-ÿŒœÆæ]+)*")
_MIN_FREQUENCY_RATIO = 3.0  # en dessous, on ne remplace pas un texte acoustiquement plausible


@lru_cache(maxsize=1)
def load_frequencies() -> dict[str, float]:
    """Fréquences Lexique383 (mot → livres + sous-titres), mises en cache."""
    path = _RESOURCES / "french_frequencies.tsv"
    if not path.exists():
        return {}
    frequencies: dict[str, float] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        fields = line.split("\t")
        if len(fields) != 2:
            continue
        try:
            frequencies[fields[0].casefold()] = float(fields[1])
        except ValueError:
            continue
    return frequencies


def word_frequency(word: str) -> float:
    """Fréquence d'un mot réel, ou 0 s'il est absent de la ressource."""
    return load_frequencies().get((word or "").casefold(), 0.0)


def phrase_frequency(text: str) -> float:
    """Fréquence d'une hypothèse = fréquence de son mot le plus rare.

    Une expression n'est crédible que si TOUS ses mots le sont. « dix verses »
    est plafonné par « verses » (~1) alors que « diverses » vaut ~27 : c'est
    ce déséquilibre, et non une règle écrite à la main, qui décide.
    """
    words = _WORD_RE.findall((text or "").casefold())
    if not words:
        return 0.0
    return min(word_frequency(word) for word in words)


def frequency_score(text: str) -> float:
    """Fréquence normalisée dans [0, 1] (log10, plafonnée à 1000 occurrences)."""
    return min(1.0, math.log10(1.0 + phrase_frequency(text)) / 3.0)


@lru_cache(maxsize=1)
def _rough_index() -> dict[str, tuple[str, ...]]:
    """Mots réels indexés par clé phonétique approximative, triés par fréquence."""
    buckets: dict[str, list[tuple[float, str]]] = {}
    for word, frequency in load_frequencies().items():
        key = rough_phone_key(word)
        if len(key) < 3:
            continue
        buckets.setdefault(key, []).append((frequency, word))
    return {
        key: tuple(word for _freq, word in sorted(values, key=lambda item: (-item[0], item[1]))[:8])
        for key, values in buckets.items()
    }


def _tokens_distance(first: str, second: str) -> int:
    """Distance d'édition entre deux courtes clés (sans dépendance externe)."""
    previous = list(range(len(second) + 1))
    for i, character in enumerate(first, 1):
        current = [i]
        for j, other in enumerate(second, 1):
            current.append(
                min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (character != other))
            )
        previous = current
    return previous[-1]


def _nearby_words(key: str, max_distance: int = 1) -> list[str]:
    """Mots de même sonorité (clé exacte ou à une lettre près), les plus fréquents d'abord."""
    index = _rough_index()
    words: list[str] = list(index.get(key, ()))
    if not words and max_distance >= 1:
        # On ne parcourt l'index qu'une fois (cache) et seulement pour les clés
        # exactement à une substitution près : pas de devinette à longue distance.
        for other_key, forms in index.items():
            if abs(len(other_key) - len(key)) > 1:
                continue
            if _tokens_distance(key, other_key) == 1:
                words.extend(forms)
        words.sort(key=lambda word: (-word_frequency(word), word))
    return words[:8]


def phonetic_candidates(text: str, limit: int = 9) -> list[str]:
    """Formes réelles sonnant comme `text`, classées par fréquence décroissante.

    Deux stratégies complémentaires : remplacer tout l'énoncé par un seul mot
    (« dix verses » → « diverses ») ou remplacer un seul jeton. Les formes non
    réelles et celles déjà présentes dans le texte sont écartées.
    """
    original = (text or "").strip()
    tokens = _WORD_RE.findall(original)
    if not tokens:
        return []
    heard_key = "".join(rough_phone_key(token) for token in tokens)
    seen: set[str] = {original.casefold()}
    results: list[tuple[float, str]] = []

    def add(candidate: str) -> None:
        key = candidate.casefold()
        if key in seen or not is_real_word(candidate):
            return
        frequency = phrase_frequency(candidate)
        if frequency <= 0:
            return
        seen.add(key)
        results.append((frequency, candidate))

    for word in _nearby_words(heard_key):
        add(word)
    for position, token in enumerate(tokens):
        for word in _nearby_words(rough_phone_key(token))[:4]:
            variant = " ".join(tokens[:position] + [word] + tokens[position + 1 :])
            add(variant)

    results.sort(key=lambda item: (-item[0], item[1]))
    return [candidate for _frequency, candidate in results[:limit]]


def rescore_phonetic(text: str, context: str = "") -> tuple[str, bool, str]:
    """Remplace `text` si un candidat sonne pareil et est nettement plus probable.

    Ne s'applique que sur une différence de fréquence nette (facteur 3) et
    jamais sur un changement protégé (e-mail, chiffres, mot-outil, casse).
    Retourne `(texte retenu, modifié, raison)` ; `context` est réservé aux
    extensions contextuelles et n'influe pas encore sur la décision.
    """
    original = (text or "").strip()
    if not original or phrase_frequency(original) <= 0:
        return original, False, ""
    for candidate in phonetic_candidates(original):
        if _has_protected_change(original, candidate):
            continue
        if phrase_frequency(candidate) >= _MIN_FREQUENCY_RATIO * phrase_frequency(original):
            return candidate, True, f"prior de fréquence ({phrase_frequency(candidate):.1f})"
    return original, False, ""
