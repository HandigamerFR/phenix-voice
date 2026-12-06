"""Mémoire de contexte inter-souffles, 100 % en RAM et sans appel système.

Retour terrain 06/12 : l'utilisateur a besoin que l'application « se souvienne »
qu'il y a un pluriel à accorder, ou que le caractère précédent ne réclame pas
d'espace, sans relire l'écran à chaque souffle (cela a déjà bloqué l'UIA).

Cette mémoire est alimentée par le texte réellement injecté et, quand elle
répond, par le texte lu dans le document. Elle ne décide rien seule : elle
fournit (1) un indice court ajouté au prompt Whisper, (2) le dernier caractère
utile à la typographie, (3) un repli pour le classement des suggestions.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from phenix_voice.postprocess.agreement import load_agreement_lexicon
from phenix_voice.postprocess.coherence import NO_SPACE_BEFORE

_WORD_RE = re.compile(r"[A-Za-zÀ-ÿŒœÆæ]+(?:['’][A-Za-zÀ-ÿŒœÆæ]+)*")
_PLURAL_DETERMINERS = frozenset({"les", "des", "ces", "plusieurs", "deux", "trois", "quatre"})


@dataclass
class ContextMemory:
    """État compact du texte qui précède le curseur.

    Attributes:
        tokens: derniers mots retenus (6 maximum, du plus ancien au plus récent).
        last_char: dernier caractère non whitespace, utile à la typographie.
        plural: vrai si le dernier groupe nominal lu semble être au pluriel.
    """

    tokens: list[str] = field(default_factory=list)
    last_char: str = ""
    plural: bool = False

    def observe(self, text: str) -> None:
        """Remplace l'état par celui du texte qui vient d'être écrit.

        Le texte peut venir duShadowBuffer (toujours disponible) ou de la lecture
        UIA (quand elle a répondu) : on ne garde que la queue, bornée, pour ne
        jamais grossir la mémoire au fil de la dictée.
        """
        if not text:
            return
        self.tokens = [m.group(0) for m in _WORD_RE.finditer(text)][-6:]
        self.last_char = next((ch for ch in reversed(text) if not ch.isspace()), "")
        self.plural = self._detect_plural()

    def _detect_plural(self) -> bool:
        """Détecte un indice de pluriel sans étiqueteur grammatical lourd.

        Deux signaux locaux suffisent pour un indice (jamais une décision) :
        un déterminant pluriel dans les derniers mots, ou une forme finale -s
        dont le singulier existe dans le lexique Lexique383 déjà embarqué.
        """
        lowered = [token.casefold() for token in self.tokens]
        if any(token in _PLURAL_DETERMINERS for token in lowered):
            return True
        if not lowered:
            return False
        last = lowered[-1]
        if len(last) < 4 or not last.endswith("s") or last.endswith(("ss", "us", "is")):
            return False
        singular = last[:-1]
        return singular in load_agreement_lexicon()

    def prompt_hint(self) -> str:
        """Indice court à ajouter au prompt Whisper, ou chaîne vide."""
        if not self.tokens:
            return ""
        hints = [" ".join(self.tokens[-3:])]
        if self.plural:
            hints.append("pluriel à accorder")
        if self.last_char == "(":
            hints.append("parenthèse ouvrante : pas d'espace après")
        elif self.last_char in NO_SPACE_BEFORE:
            hints.append("pas d'espace avant la ponctuation")
        return " Indice de contexte : " + " ; ".join(hints) + "."

    def preceding_char(self) -> str:
        """Dernier caractère non blanc à utiliser pour la typographie."""
        return self.last_char
