"""Classement des suggestions de correction par pertinence contextuelle (issue #23, chantier cœur).

Remplace le classement purement acoustique par une combinaison de signaux
locaux : conformité au dictionnaire, recouvrement avec le texte environnant,
proximité avec le souffle dicté et fréquence dans les corrections *validées*
par l'utilisateur. Aucun réseau, aucun modèle lourd, aucun poids appris en
aveugle : les poids sont constants, seules les données viennent de l'utilisateur.
"""

from __future__ import annotations

import json
import os
import re
import time
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Callable

from phenix_voice.postprocess.dragon_vocab import is_known_word

_WORD_RE = re.compile(r"[A-Za-zÀ-ÿŒœÆæ]+(?:['’][A-Za-zÀ-ÿŒœÆæ]+)*")
_EMAIL_RE = re.compile(r"\S*@\S+|\bwww\.\S+|\bhttps?://\S+", re.IGNORECASE)
_DIGIT_RE = re.compile(r"\d+")

# Mots-outils que le score contextuel ne doit JAMAIS remplacer tout seul.
# Retour terrain 05/12 : le classement changeait « est » en « et » et « une »
# en « UN » parce que ces formes sont fréquentes dans le contexte. Un mot-outil
# mal reconnu doit passer par la fenêtre de correction, pas par le rerank.
_FUNCTION_WORDS = frozenset(
    """a à au aux avec ce ces cette ces dans de des du en et est ete été sont son sa ses
    je j il elle on nous vous ils elles le la les leur leurs ma mes mon mes ne pas ni ou
    oui que qui quoi pour par sur sous un une des vos ton ta tes se sa son sans plus me te
    y ai as avons avez ont etait étaient etant ayant etre être""".split()
)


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


_FREQUENCY_CACHE: dict[str, tuple[float, Counter[str]]] = {}
_FREQUENCY_TTL_S = 30.0


def load_choice_frequencies(log_path: str | Path = "logs/injection_trace.jsonl") -> Counter[str]:
    """Compte les mots des corrections appliquées (journal local), avec cache TTL.

    Retour terrain 06/12 : le journal grossit à chaque `stt_stage`, donc une clé
    mtime/taille invalidait le cache à chaque souffle et relisait 5 Mo en
    permanence — jusqu'au blocage. On garde le résultat 30 s ; une correction
    validée est donc prise en compte au plus tard 30 s après.
    """
    frequencies: Counter[str] = Counter()
    # Retour 08/12 : les corrections validées avec l'ancien système ne sont
    # pas fiables. Leur fréquence n'alimente le score que sur activation.
    if os.environ.get("PHENIX_USE_VALIDATED_CORRECTIONS", "0") != "1":
        return frequencies
    path = Path(log_path)
    if not path.exists():
        return frequencies
    key = str(path.resolve())
    now = time.monotonic()
    cached = _FREQUENCY_CACHE.get(key)
    if cached is not None and now - cached[0] < _FREQUENCY_TTL_S:
        return cached[1]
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
    _FREQUENCY_CACHE[key] = (now, frequencies)
    return frequencies


def score_candidate(
    alternative: str,
    base: str,
    context: str,
    personal_words: set[str],
    is_valid: Callable[[str], bool],
    frequencies: Counter[str] | None = None,
    language_model: object | None = None,
    context_features: dict[str, object] | None = None,
) -> float:
    """Score dans [0,1] : pertinence d'une suggestion pour le souffle en cours."""
    words = _words(alternative)
    if not words:
        return 0.0
    personal = {_key(w) for w in personal_words}
    freq = frequencies or Counter()
    # Un mot reconnu par le vocabulaire Dragon est considéré valide même si
    # Grammalecte ne le connaît pas (signal faible, jamais de suppression).
    valid_ratio = sum(
        1.0 for w in words if _key(w) in personal or is_valid(w) or is_known_word(w)
    ) / len(words)
    context_words = {_key(w) for w in _words(context)}
    overlap = sum(1.0 for w in words if _key(w) in context_words) / len(words)
    longest = max(len(alternative), len(base), 1)
    edit = 1.0 - min(1.0, _edit_distance(alternative, base) / longest)
    learned = sum(min(1.0, freq[_key(w)] / 3.0) for w in words) / len(words)
    lm_score = language_model.score(alternative) if language_model is not None else 0.5
    score = 0.25 * valid_ratio + 0.25 * overlap + 0.20 * edit + 0.10 * learned + 0.20 * lm_score
    # Indices de contexte (pluriel/féminin) : bonus faible, jamais décisif.
    features = context_features or {}
    if features.get("plural") and words:
        plural_ratio = sum(1.0 for w in words if w.casefold().endswith(("s", "x"))) / len(words)
        score += 0.03 * plural_ratio
    if features.get("feminine") and words:
        feminine_ratio = sum(1.0 for w in words if w.casefold().endswith("e")) / len(words)
        score += 0.02 * feminine_ratio
    return score


def _has_protected_change(base: str, candidate: str) -> bool:
    """Vrai si l'alternative modifie un élément que le rerank ne doit pas toucher.

    Garde-fous issus du retour terrain 05/12 : adresses e-mail/URL, suites de
    chiffres, mots-outils et passage de la casse Usuelle à LA CASSE MAJUSCULE.
    Le classement peut proposer ces changements dans la fenêtre de correction ;
    il ne doit jamais les appliquer tout seul à la dictée directe.
    """
    base_emails = {m.group(0).casefold() for m in _EMAIL_RE.finditer(base)}
    cand_emails = {m.group(0).casefold() for m in _EMAIL_RE.finditer(candidate)}
    if base_emails or cand_emails:
        if base_emails != cand_emails:
            return True
    if _DIGIT_RE.findall(base) != _DIGIT_RE.findall(candidate):
        return True
    base_words = [w.casefold() for w in _words(base)]
    cand_words = [w.casefold() for w in _words(candidate)]
    for word in set(base_words) ^ set(cand_words):
        if word in _FUNCTION_WORDS:
            return True
    # « Une » → « UN » : même mot à la casse près, mais changement radical de
    # graphie (majuscules) ; on refuses ce type de transformation silencieuse.
    for before, after in zip(base_words, cand_words):
        if before and after and before[0].isupper() != after[0].isupper():
            return True
        if before.isalpha() and after.isalpha() and before.isupper() != after.isupper():
            return True
    return False


def choose_best_text(
    text: str,
    alternatives: list[str],
    base: str,
    context: str,
    personal_words: set[str],
    is_valid: Callable[[str], bool],
    frequencies: Counter[str] | None = None,
    language_model: object | None = None,
    margin: float = 0.12,
) -> tuple[str, bool]:
    """Choisi une alternative en dictée directe si elle dépasse largement le texte du STT.

    Sécurité : le texte principal gagne les égalités ; on ne remplace jamais
    avec un mot inconnu du dictionnaire personnel/français, ni un mot-outil,
    ni une adresse, ni un changement de casse (retour terrain 05/12). La marge
    est passée de 0,05 à 0,12 après les remplacements erronés « est » → « et ».
    """
    candidates = [text] + [
        alt
        for alt in (alternatives or [])
        if alt and alt != text and not _has_protected_change(text, alt)
    ]
    if len(candidates) < 2:
        return text, False
    scored = [
        (
            score_candidate(
                c, base, context, personal_words, is_valid, frequencies, language_model
            ),
            c,
        )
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
    context_features: dict[str, object] | None = None,
) -> list[str]:
    """Trie les suggestions par score décroissant, combinaisons reléguées en fin."""
    penalty = {"stt-combo": 0.12}
    keys = origins or [""] * len(alternatives)
    scored = [
        (
            score_candidate(
                alt,
                base,
                context,
                personal_words,
                is_valid,
                frequencies,
                language_model,
                context_features,
            )
            - penalty.get(origin, 0.0),
            index,
            alt,
        )
        for index, (alt, origin) in enumerate(zip(alternatives, keys))
    ]
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [alt for _, _, alt in scored]
