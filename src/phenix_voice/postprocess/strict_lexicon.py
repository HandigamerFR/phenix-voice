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

from phenix_voice.postprocess.agreement import load_agreement_lexicon
from phenix_voice.postprocess.dragon_vocab import is_known_word
from phenix_voice.postprocess.homophones import load_homophone_index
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
def _allowed_words() -> frozenset[str]:
    """Union des formes autorisées, normalisées en minuscules."""
    allowed: set[str] = set()
    allowed.update(word.casefold() for word in load_homophone_index()[0])
    allowed.update(word.casefold() for forms in load_agreement_lexicon().values() for word in forms)
    allowed.update(word.casefold() for word in load_personal_vocabulary())
    allowed.update(_COMMAND_WORDS)
    return frozenset(allowed)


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


def refresh() -> None:
    """Recharge les caches après l'ajout d'un mot par épellation/correction."""
    _allowed_words.cache_clear()
