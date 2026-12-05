"""Origine des suggestions de « Corriger ça » (issue #23-a).

Fonction pure, sans GPU ni UI : à partir du texte retenu et de la liste
d'alternatives affichées, elle étiquette chaque suggestion :

- ``symbol``        : forme orale ambiguë (« euro » → « € » ou « euro ») ;
- ``agreement``     : variante d'accord réelle issue de Lexique383 ;
- ``homophone``     : même prononciation, graphie différente (corpus MFA local) ;
- ``stt-unit``      : une seule position diffère (substitution unitaire du STT) ;
- ``stt-combo``     : deux positions ou plus diffèrent (combinaison du STT).

Ces origines sont journalisées avec la liste finale et transmises à la fenêtre
de correction pour un badge court. Aucune modification du décodage Whisper :
la distinction unité/combinaison est déduite du texte, pas des jetons.
"""

from __future__ import annotations

import re

from phenix_voice.postprocess.agreement import load_agreement_lexicon
from phenix_voice.postprocess.homophones import are_homophones

_WORD_RE = re.compile(r"[^\W_]+(?:['’][^\W_]+)*", re.UNICODE)


def _tokens(text: str) -> list[str]:
    """Mots en minuscules d'un texte (la ponctuation de bord n'est pas un mot)."""
    return [m.group(0).casefold() for m in _WORD_RE.finditer(text or "")]


def classify_alternatives(
    base: str, alternatives: list[str] | None, symbol_choices: list[str] | None = None
) -> list[str]:
    """Retourne l'origine de chaque alternative, dans le même ordre que `alternatives`."""
    symbols = {s.strip().casefold() for s in (symbol_choices or []) if s and s.strip()}
    lexicon = load_agreement_lexicon()
    base_tokens = _tokens(base)
    origins: list[str] = []
    for alt in alternatives or []:
        text = (alt or "").strip()
        if text.casefold() in symbols:
            origins.append("symbol")
            continue
        alt_tokens = _tokens(text)
        if len(base_tokens) == len(alt_tokens):
            diffs = [i for i, (x, y) in enumerate(zip(base_tokens, alt_tokens)) if x != y]
            if len(diffs) == 1:
                x, y = base_tokens[diffs[0]], alt_tokens[diffs[0]]
                family = set(lexicon.get(x, ())) | set(lexicon.get(y, ()))
                if x in family and y in family:
                    origins.append("agreement")
                    continue
                if are_homophones(x, y):
                    origins.append("homophone")
                    continue
            if len(diffs) <= 1:
                origins.append("stt-unit")
                continue
        origins.append("stt-combo")
    return origins


def sort_by_origin(base: str, alternatives: list[str] | None) -> list[str]:
    """Replace les combinaisons après les substitutions unitaires (tri stable)."""
    items = list(alternatives or [])
    origins = classify_alternatives(base, items)
    order = {"stt-unit": 0, "homophone": 1, "agreement": 1, "symbol": 1, "stt-combo": 2}
    return [
        alt for alt, origin in sorted(zip(items, origins), key=lambda pair: order.get(pair[1], 1))
    ]
