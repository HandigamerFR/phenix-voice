"""Mode strict optionnel : ne laisser passer que des formes connues.

Ce n'est PAS activé par défaut. Quand `--strict-dict` est demandé, toute
hypothèse Whisper contenant un mot inconnu est **rejetée** : rien n'est écrit,
un message invite à utiliser le mode épellation, et l'événement est journalisé.

Le vocabulaire autorisé réunit :
- le vocabulaire Dragon nettoyé (`dragon_vocab`) ;
- le dictionnaire phonémique MFA et les formes Lexique383 ;
- le vocabulaire personnel validé ;
- le vocabulaire des commandes vitales (sinon « Effacer ça » serait rejeté).

Aucune suppression silencieuse hors mode strict.
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

from phenix_voice.postprocess.agreement import load_agreement_lexicon
from phenix_voice.postprocess.dragon_vocab import is_known_word, load_known_forms, normalize
from phenix_voice.postprocess.homophones import load_homophone_index, phonetic_distance
from phenix_voice.postprocess.lexical_filter import load_personal_vocabulary

_WORD_RE = re.compile(r"[^\W_]+(?:['’][^\W_]+)*", re.UNICODE)

# Formes des commandes et de sécurité : elles ne sont pas des mots de dictionnaire
# mais doivent rester reconnaissables même en mode strict.
_COMMAND_WORDS = frozenset(
    """phénix phenix repos écoute écouter couper arrêter stop effacer efface effacez
    effacé effacer ça oups annuler sans apprendre valider la correction appliquer
    choisir choix numéro occurrence sélectionner sélectionne selectionner copier copiez
    restaurer restaure restaurez corriger corrigez corrige correction mode épellation
    épellation fin passer en dictée nouveau paragraphe point à la ligne virgule point
    d'interrogation d'exclamation arobase astérisque ouvrir le studio que puis-je dire
    très bien merci stop""".split()
)


@lru_cache(maxsize=1)
def _common_words() -> frozenset[str]:
    """Base française versionnée, disponible même sans MFA dérivé (CI)."""
    resources = Path(__file__).resolve().parent.parent / "resources"
    words: set[str] = set()
    for name in ("french_common_words.txt", "french_lexicon.txt"):
        path = resources / name
        if not path.exists():
            continue
        words.update(
            word.casefold()
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.startswith("#")
            for word in line.split()
        )
    return frozenset(words)


def _source_words() -> set[str]:
    """Formes canoniques de toutes les ressources locales (accents conservés)."""
    words: set[str] = set(load_homophone_index()[0])
    for forms in load_agreement_lexicon().values():
        words.update(forms)
    words.update(load_personal_vocabulary())
    words.update(_COMMAND_WORDS)
    words.update(_common_words())
    return words


@lru_cache(maxsize=1)
def _allowed_words() -> frozenset[str]:
    """Union des formes autorisées, normalisées en minuscules."""
    return frozenset(word.casefold() for word in _source_words())


@lru_cache(maxsize=1)
def _canonical_index() -> dict[str, tuple[str, ...]]:
    """Clé normalisée → formes canoniques, pour proposer un remplacement."""
    index: dict[str, set[str]] = {}
    for word in _source_words():
        key = normalize(word)
        if len(key) >= 3:
            index.setdefault(key, set()).add(word)
    return {
        key: tuple(sorted(forms, key=lambda form: (len(form), form)))
        for key, forms in index.items()
    }


def is_word_known(word: str) -> bool:
    """Vrai si un mot est autorisé par l'une des ressources locales."""
    cleaned = (word or "").strip(" .,;:!?«»()[]\"'’").casefold()
    if not cleaned or len(cleaned) <= 1 or cleaned.isdigit():
        return True
    if cleaned in _allowed_words():
        return True
    # Les formes apostrophiées sont vérifiées morceau par morceau.
    parts = [part for part in re.split(r"['’]", cleaned) if len(part) > 1]
    if parts and all(part in _allowed_words() for part in parts):
        return True
    return is_known_word(cleaned)


def missing_words(text: str) -> list[str]:
    """Mots d'un énoncé absents du vocabulaire autorisé."""
    return [
        match.group(0)
        for match in _WORD_RE.finditer(text or "")
        if not is_word_known(match.group(0))
    ]


def _edit_distance(a: str, b: str) -> int:
    """Distance de Levenshtein sur deux courtes clés normalisées."""
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (ca != cb)))
        previous = current
    return previous[-1]


@lru_cache(maxsize=1)
def _priority_forms() -> frozenset[str]:
    """Mots personnels et commandes, favorisés sans décision automatique aveugle."""
    forms = {word.casefold() for word in load_personal_vocabulary()}
    forms.update(word.casefold() for word in _COMMAND_WORDS)
    return frozenset(forms)


def best_replacement(word: str) -> str | None:
    """Retourne la forme connue la plus proche, ou `None` si le choix est ambigu.

    Règle générale, aucun cas particulier : on parcourt le lexique (même
    longueur ou ±1, même initiale, distance ≤ 1) et on pondère chaque candidat
    par sa proximité phonétique et son origine — mot personnel ou commande,
    puis vocabulaire Dragon, puis lexique général. Une marge nette est exigée
    sur le deuxième candidat : en cas de doute on n'écrit rien.
    """
    key = normalize(word)
    if len(key) < 4:
        return None
    index = _canonical_index()
    priority = _priority_forms()
    scored: list[tuple[int, str]] = []
    for other_key, forms in index.items():
        if abs(len(other_key) - len(key)) > 1 or other_key[:1] != key[:1]:
            continue
        distance = _edit_distance(key, other_key)
        if distance > 1:
            continue
        for form in forms:
            score = -4 * distance - 2 * phonetic_distance(word, form)
            if normalize(form) in priority:
                score += 6
            elif is_known_word(form):
                score += 2
            scored.append((score, form))
    if not scored:
        return None
    scored.sort(key=lambda item: (-item[0], item[1]))
    best_score, best = scored[0]
    second_score = scored[1][0] if len(scored) > 1 else -999
    if best_score - second_score < 2:
        return None
    return best


def repair_text(text: str) -> tuple[str, list[tuple[str, str]]]:
    """Remplace les mots inconnus par leur forme proche unique.

    Retourne `(texte réparé, paires original→corrigé)`. Les mots ambigus sont
    laissés tels quels : le mode strict les rejettera ensuite.
    """
    repairs: list[tuple[str, str]] = []
    result = text or ""

    def substitute(match: re.Match[str]) -> str:
        original = match.group(0)
        if is_word_known(original):
            return original
        replacement = best_replacement(original)
        if replacement is None:
            return original
        repairs.append((original, replacement))
        return replacement

    result = _WORD_RE.sub(substitute, result)
    return result, repairs


def refresh() -> None:
    """Recharge les caches après l'ajout d'un mot par épellation/correction."""
    _allowed_words.cache_clear()
    _canonical_index.cache_clear()
    _priority_forms.cache_clear()
    _common_words.cache_clear()
    # Les sources peuvent avoir été reconstruites avec un chemin temporaire
    # (tests) ou modifiées par une épellation : on repart des fichiers réels.
    load_homophone_index.cache_clear()
    load_known_forms.cache_clear()
