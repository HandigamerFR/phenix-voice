"""Règles d'espacement du français pour les indices de contexte.

Références consultées le 06/12 : guide de style OCDE (ponctuation), charte
orthotypographique du Journal officiel (URL/e-mail, nombres), tableaux de
l'Imprimerie nationale repris par grammaire.org et Portail linguistique du Canada.

Ce module est PUR : aucune lecture d'écran, aucun effet de bord. Il produit des
indices courts destinés au prompt Whisper et à la fenêtre de correction. Il ne
modifie jamais silencieusement le texte validé par l'utilisateur.
"""

from __future__ import annotations

import re

# Signes simples : collés au mot précédent, une espace après.
_SIMPLE_TRAILING = frozenset(".,…")
# Signes doubles : espace insécable avant, espace après.
_DOUBLE_TRAILING = frozenset(";:!?")
# Jamais d'espace de part et d'autre (ou jamais après pour l'ouvrant).
_NO_SPACE = frozenset("'’-/@#")
_OPENING = frozenset("([{")
_CLOSING = frozenset(")]}")
_GUILLEMET_OUV = "«"
_GUILLEMET_FERM = "»"
_ORDINAL_RE = re.compile(r"^\d+(er|re|e|eme|ème)$", re.IGNORECASE)
_UNITS = frozenset("""kg g mg km m cm mm h min s ms °C % € $ £ Hz W kW V A €/kg km/h""".split())


def rule_after_char(char: str) -> str:
    """Indice d'espacement pour le MOT suivant d'après le dernier caractère."""
    if not char or char.isspace():
        return ""
    if char in ("'", "’"):
        return "élision : pas d'espace après l'apostrophe"
    if char == "-":
        return "trait d'union : pas d'espace"
    if char in _NO_SPACE:
        return f"pas d'espace après « {char} »"
    if char in _OPENING:
        return f"parenthèse/crochet ouvrant : pas d'espace après « {char} »"
    if char == _GUILLEMET_OUV:
        return "guillemet ouvrant : espace insécable après"
    if char in _SIMPLE_TRAILING or char in _DOUBLE_TRAILING:
        return f"espace après « {char} » ; pas d'espace devant"
    if char in _CLOSING or char == _GUILLEMET_FERM:
        return f"espace après « {char} » sauf ponctuation"
    if char.isdigit():
        return "chiffre : espace insécable avant unité/%/€, virgule décimale sans espace"
    return "espace ordinaire avant le mot suivant"


def rule_before_token(token: str) -> str:
    """Indice d'espacement quand le prochain souffle COMMENCE par `token`."""
    first = (token or "")[:1]
    if not first:
        return ""
    if token in _UNITS or first in "%€$£":
        return "espace insécable avant le symbole/unité"
    if first == _GUILLEMET_OUV:
        return "guillemet ouvrant : espace avant, espace insécable après"
    if first == _GUILLEMET_FERM:
        return "guillemet fermant : espace insécable avant, espace après"
    if first in _OPENING:
        return "parenthèse/crchet : espace avant si après un mot, pas dedans"
    if first in _CLOSING or first in _SIMPLE_TRAILING:
        return "pas d'espace avant la ponctuation fermante"
    if first in _DOUBLE_TRAILING:
        return "espace insécable avant « : ; ! ? »"
    if first in _NO_SPACE:
        return f"pas d'espace autour de « {first} »"
    if _ORDINAL_RE.match(token):
        return "ordinal soudé au chiffre (1er, 2e)"
    return ""


def describe_tail(text: str) -> str:
    """Indice compact décrivant la fin d'un texte déjà écrit."""
    tail = (text or "").rstrip()
    if not tail:
        return ""
    last = (tail.split() or [""])[-1]
    rules = [rule_after_char(tail[-1])]
    if _ORDINAL_RE.match(last):
        rules.append("ordinal soudé au chiffre")
    if last in ("M.", "Mme", "Dr", "Pr", "Me"):
        rules.append("titre abrégé : espace puis nom propre")
    return " ; ".join(rule for rule in rules if rule)
