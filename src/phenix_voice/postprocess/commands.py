"""Registre de commandes paramétrées (issue #27, prototype).

Remplace l'enum fermée pour les commandes du type « verbe + texte cible » :
ajouter un verbe = une entrée ici, sans toucher au STT ni à `punctuation.py`.
Les offsets sont ceux du document cible (UIA), indépendants des souffles.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from phenix_voice.postprocess.punctuation import NUMBER_WORDS, command_keys

# Suffixe de numérotation d'occurrence : « occurrence deux », « numéro 3 ».
_OCCURRENCE_RE = re.compile(
    r"\s+(?:occurrence|occurence|numéro|numero)\s+(.+)$", re.IGNORECASE
)


@dataclass(frozen=True)
class CommandSpec:
    """Définition d'une commande : verbes tolérés, cible requise, modifie le document."""

    name: str
    verbs: tuple[str, ...]
    needs_target: bool
    modifies_document: bool


COMMANDS: dict[str, CommandSpec] = {
    "corriger": CommandSpec("corriger", ("corriger", "corrigez", "corrige"), True, True),
    "sélectionner": CommandSpec(
        "sélectionner", ("sélectionner", "sélectionne", "selectionner"), True, False
    ),
    "copier": CommandSpec("copier", ("copier", "copiez", "copie"), False, False),
    "restaurer": CommandSpec("restaurer", ("restaurer", "restaure", "restaurez"), True, True),
}


def _occurrence_of(word: str) -> int:
    """Convertit « deux » / « 2 » en numéro d'occurrence (0 = première)."""
    for candidate in command_keys(word):
        if candidate in NUMBER_WORDS:
            return NUMBER_WORDS[candidate]
        if candidate.isdigit():
            return int(candidate)
    return 0


def match_command(text: str) -> tuple[str, str, int] | None:
    """Retourne `(nom, cible, occurrence)` si l'énoncé est une commande du registre."""
    if not text or not text.strip():
        return None
    norm = " ".join((text or "").strip().casefold().replace("’", "'").split())
    for spec in COMMANDS.values():
        for verb in spec.verbs:
            verb_keys = command_keys(verb)
            for key in sorted(verb_keys, key=len, reverse=True):
                if not norm.startswith(key):
                    continue
                # Évite qu'une forme courte (« corrige ») morde sur « corriger ».
                if len(norm) > len(key) and not norm[len(key)].isspace():
                    continue
                rest = norm[len(key) :].strip()
                if not spec.needs_target:
                    if not rest:
                        return spec.name, "", 0
                    continue
                if not rest:
                    continue
                target = rest
                # « Corriger le mot X » lève l'homophonie ça/chat : sans ce
                # marqueur, on garde « Corriger ça » = dernier souffle.
                target = re.sub(
                    r"^(?:le\s+mot|la\s+mot|mot)\s+", "", target, flags=re.IGNORECASE
                ).strip()
                occurrence = 0
                m_occ = _OCCURRENCE_RE.search(target)
                if m_occ:
                    target = rest[: m_occ.start()].strip()
                    occurrence = _occurrence_of(m_occ.group(1).strip())
                if target and target != "ça":
                    return spec.name, target, occurrence
    return None
