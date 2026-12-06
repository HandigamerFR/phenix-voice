"""Rejet des hallucinations connues du décodeur Whisper local.

Retour terrain 14/11 et 05/12 : sur du bruit ou de la non-parole, le modèle
injecte parfois « Sous-titrage Société Radio-Canada » — une chaîne apprise
lors de son entraînement, sans rapport avec la dictée. On la détecte par
motifs textuels avant toute insertion, et on l'écarte aussi des alternatives
afin qu'elle ne réapparaisse pas dans la fenêtre de correction.

Aucun modèle supplémentaire : simple filtre déterministe, 100 % local.
"""

from __future__ import annotations

import re
import unicodedata

# Variantes observées dans les journaux et formes proches attendues : le texte
# peut être ponctué, en majuscules ou accents retirés par la post-correction.
# Une hallucination Whisper peut produire des dizaines de milliers de
# caractères répétés. On ne normalise/parcourt que le début : le motif parasite
# apparaît toujours en tête, et cela évite de bloquer le thread STT.
_MAX_SCAN = 2000

_HALLUCINATION_PATTERNS = (
    re.compile(r"\bsous[\s-]?titrages?\b", re.IGNORECASE),
    re.compile(r"\bradio[\s-]?canada\b", re.IGNORECASE),
    re.compile(r"\bsoci[eé]t[eé]\s+radio\b", re.IGNORECASE),
)


def _fold(text: str) -> str:
    """Normalise accents et casse pour rendre le filtre tolérant aux variantes STT."""
    decomposed = unicodedata.normalize("NFKD", (text or "")[:_MAX_SCAN])
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).casefold()


def is_hallucination(text: str) -> bool:
    """Vrai si le segment ressemble à une phrase de sous-titrage parasite.

    La détection est volontairement étroite : on ne rejette que les motifs
    signalés au terrain, jamais un segment simplement court ou hésitant.
    """
    folded = _fold(text)
    if not folded.strip():
        return False
    return any(pattern.search(folded) for pattern in _HALLUCINATION_PATTERNS)


def filter_hallucinations(alternatives: list[str]) -> list[str]:
    """Retire des alternatives les hypothèses de sous-titrage parasite."""
    return [alt for alt in (alternatives or []) if not is_hallucination(alt)]
