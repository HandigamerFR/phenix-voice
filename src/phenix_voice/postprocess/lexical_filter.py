"""Filtrage lexical des suggestions de correction (issue #26).

On ne touche **jamais** au texte dicté par défaut : seul le contenu de la
fenêtre « Corriger ça » est filtré. Les mots du vocabulaire personnel (jargon,
noms, acronymes) sont explicitement exemptés — le dictionnaire ne doit pas
décider à la place de l'utilisateur.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Callable

from phenix_voice.postprocess.punctuation import SpokenFormStore

_WORD_RE = re.compile(r"[A-Za-zÀ-ÿŒœÆæ]+(?:['’][A-Za-zÀ-ÿŒœÆæ]+)*")

# Acronymes techniques du projet, déjà préservés de la normalisation de casse.
_TECHNICAL_WORDS = frozenset(
    {
        "amd",
        "nvidia",
        "otan",
        "gpu",
        "cpu",
        "vram",
        "directml",
        "onnx",
        "windows",
        "lora",
        "mfa",
        "uia",
        "ui",
        "whisper",
        "phénix",
        "phenix",
        "ia",
        "rtx",
    }
)


_PERSONAL_CACHE: tuple[float, set[str]] | None = None
_PERSONAL_TTL_S = 30.0


def invalidate_personal_vocabulary() -> None:
    """Force le prochain `load_personal_vocabulary()` à relire les fichiers.

    Appelé après une modification EXPLICITE du vocabulaire (éditeur, issue
    #44) : sans cela, la paire ajoutée ne serait prise en compte qu'à
    l'expiration du cache TTL de 30 s.
    """
    global _PERSONAL_CACHE
    _PERSONAL_CACHE = None


def load_personal_vocabulary() -> set[str]:
    """Mots écrits par l'utilisateur et acceptés malgré le dictionnaire.

    Cache TTL 30 s (retour 06/12) : le vocabulaire ne change qu'après une
    validation explicite, il est inutile de rouvrir les fichiers à chaque souffle.
    """
    global _PERSONAL_CACHE
    now = time.monotonic()
    if _PERSONAL_CACHE is not None and now - _PERSONAL_CACHE[0] < _PERSONAL_TTL_S:
        return _PERSONAL_CACHE[1]
    words = {w.casefold() for w in _TECHNICAL_WORDS}
    try:
        words.update(w.casefold() for w in SpokenFormStore().forms.values())
    except (OSError, ValueError, TypeError):
        pass
    # Vocabulaire importé de Dragon (liste personnelle exportée en XML).
    dragon = Path("user_data/dragon_vocab.json")
    try:
        if dragon.exists():
            data = json.loads(dragon.read_text(encoding="utf-8"))
            words.update(str(w).casefold() for w in (data.get("words") or ()) if str(w).strip())
    except (OSError, ValueError, TypeError):
        pass
    path = Path("user_data/learned_rules.json")
    try:
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            for bucket in ("word_rules", "utterance_rules"):
                for key, value in (data.get(bucket) or {}).items():
                    words.update({str(key).casefold(), str(value).casefold()})
    except (OSError, ValueError, TypeError):
        pass
    _PERSONAL_CACHE = (now, words)
    return words


def filter_alternatives(
    alternatives: list[str],
    is_valid: Callable[[str], bool],
    personal_words: set[str] | None = None,
) -> list[str]:
    """Garde seulement les suggestions dont tous les mots sont français ou personnels."""
    personal = {w.casefold() for w in (personal_words or set())}
    kept: list[str] = []
    for alt in alternatives or []:
        words = [m.group(0) for m in _WORD_RE.finditer(alt or "")]
        if not words:
            continue
        if all(w.casefold() in personal or is_valid(w) for w in words):
            kept.append(alt)
    return kept
