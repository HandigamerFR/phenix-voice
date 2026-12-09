"""Mémoire de contexte inter-souffles, 100 % en RAM et sans appel système.

Retour terrain 06/12 : l'utilisateur a besoin que l'application « se souvienne »
du pluriel à accorder, de la casse attendue ou du caractère qui précède le curseur,
sans relire l'écran à chaque souffle (cela a déjà bloqué l'UIA deux fois).

La mémoire ne décide rien seule : elle fournit un indice court au prompt Whisper
et le dernier caractère utile à la typographie. Les indices sont volontairement
faibles — un pluriel mal détecté ne doit jamais réécrire le texte à l'insu de
l'utilisateur. Aucun appel Win32/UIA n'est fait ici.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from phenix_voice.postprocess.agreement import load_agreement_lexicon
from phenix_voice.postprocess.coherence import NO_SPACE_BEFORE
from phenix_voice.postprocess.french_typography import describe_tail
from phenix_voice.postprocess.homophones import load_homophone_index

_WORD_RE = re.compile(r"[^\W_]+(?:['’][^\W_]+)*", re.UNICODE)
_PLURAL_DETERMINERS = frozenset(
    {"les", "des", "ces", "plusieurs", "deux", "trois", "quatre", "cinq", "six", "dix"}
)
_FEMININE_DETERMINERS = frozenset({"la", "une", "cette", "toute", "quelque", "mainte"})
_MASCULINE_DETERMINERS = frozenset({"le", "un", "ce", "tout", "quel", "chaque"})
# Mots fréquents terminés par -s qui sont des SINGULIERS/invariables : on ne
# veut pas leur coller un indice « pluriel » (limite connue, documentée).
_NOT_PLURAL = frozenset(
    {
        "sous",
        "vis",
        "bus",
        "plus",
        "toujours",
        "plusieurs",
        "après",
        "avec",
        "sans",
        "vers",
        "chez",
        "dans",
        "ces",
        "ses",
        "mes",
        "tes",
        "nos",
        "vos",
        "les",
        "des",
        "pas",
        "mais",
        "ainsi",
        "alors",
        "avant",
        "depuis",
    }
)
_SENTENCE_END = frozenset(".!?…")


@lru_cache(maxsize=1)
def _known_plural_forms() -> frozenset[str]:
    """Formes plausibles de pluriel, croisées entre ressources locales.

    - Lexique383 donne les familles d'accord (`chat/chats`, `petit/petits`) ;
    - le dictionnaire phonémique MFA contient les pluriels irréguliers
      (`cheval/chevaux`, `eau/eaux`, `bijou/bijoux`, `journal/journaux`).

    On génère peu de candidats et on ne garde que ceux qui existent réellement
    dans au moins une des deux ressources.
    """
    words, _families = load_homophone_index()
    lexicon = load_agreement_lexicon()
    found: set[str] = set()

    for word in words:
        if len(word) < 3:
            continue
        candidates: list[str] = []
        if word.endswith("al"):
            candidates.append(word[:-2] + "aux")
        if word.endswith("eau") or word.endswith("ou") or word.endswith("eu"):
            candidates.append(word + "x")
        candidates.append(word + "s")
        for candidate in candidates:
            if len(candidate) >= 4 and candidate in words:
                found.add(candidate)
    # Toutes les formes de famille sont des formes réelles ; une forme qui a un
    # singulier dans sa famille est un pluriel (ou une forme fléchie).
    for forms in lexicon.values():
        for form in forms:
            if len(form) >= 4 and form.endswith(("s", "x")) and form not in _NOT_PLURAL:
                found.add(form)
    # Ressource versionnée (contrairement au dictionnaire MFA dérivé, ignoré
    # par Git) : les pluriels irréguliers restent détectables en CI.
    irregular = Path(__file__).resolve().parent.parent / "resources" / "pluriels_irreguliers.txt"
    if irregular.exists():
        for line in irregular.read_text(encoding="utf-8").splitlines():
            fields = line.split("\t")
            if len(fields) >= 2 and not line.startswith("#"):
                found.add(fields[1].strip().casefold())
    return frozenset(found)


@dataclass
class ContextMemory:
    """État compact du texte qui précède le curseur.

    Attributes:
        tokens: derniers mots retenus (6 maximum, du plus ancien au plus récent).
        last_char: dernier caractère non blanc, utile à la typographie.
        plural: indice de pluriel pour le prochain accord.
        feminine: indice de genre féminin quand le lexique le permet.
        sentence_start: vrai si une majuscule est attendue en tête du prochain mot.
        special: ``email/url``, ``number``, ``mot composé`` ou ``""``.
        space_rule: règle d'espacement déduite de la fin du texte (typographie FR).
    """

    tokens: list[str] = field(default_factory=list)
    last_char: str = ""
    plural: bool = False
    feminine: bool = False
    sentence_start: bool = True
    special: str = ""
    space_rule: str = ""

    def observe(self, text: str) -> None:
        """Remplace l'état par celui du texte qui vient d'être écrit.

        Le texte vient du ShadowBuffer (toujours disponible) ou de la lecture UIA
        quand elle a répondu. On ne garde que la queue, bornée, pour ne jamais
        faire grossir la mémoire au fil de la dictée.
        """
        if not text:
            return
        self.tokens = [m.group(0) for m in _WORD_RE.finditer(text)][-6:]
        self.last_char = next((ch for ch in reversed(text) if not ch.isspace()), "")
        self.sentence_start = (not self.last_char) or self.last_char in _SENTENCE_END
        self.plural = self._detect_plural()
        self.feminine = self._detect_feminine()
        self.special = self._detect_special(text)
        self.space_rule = describe_tail(text)

    def _detect_plural(self) -> bool:
        """Indice de pluriel : déterminant, forme du lexique ou pluriel irrégulier."""
        lowered = [token.casefold() for token in self.tokens]
        if any(token in _PLURAL_DETERMINERS for token in lowered):
            return True
        if not lowered or lowered[-1] in _NOT_PLURAL:
            return False
        last = lowered[-1]
        # Un singulier a souvent des pluriels dans sa famille d'accords : on ne
        # peut donc PAS en déduire que le mot COURANT est au pluriel. Seule la
        # forme elle-même compte (croisement Lexique383 + MFA).
        return last in _known_plural_forms()

    def _detect_feminine(self) -> bool:
        """Indice de genre : déterminant ou famille d'accords contenant -e."""
        lowered = [token.casefold() for token in self.tokens]
        if any(token in _FEMININE_DETERMINERS for token in lowered):
            return True
        if any(token in _MASCULINE_DETERMINERS for token in lowered):
            return False
        if not lowered:
            return False
        last = lowered[-1]
        family = set(load_agreement_lexicon().get(last, ()))
        return any(form != last and form.endswith("e") for form in family)

    def _detect_special(self, text: str) -> str:
        """Détecte un contexte où il ne faut pas appliquer d'accord automatique."""
        last = (text.split() or [""])[-1]
        if "@" in last or "www." in last or (last.count(".") > 1):
            return "email/url"
        if "-" in last:
            return "mot composé"
        if any(ch.isdigit() for ch in last):
            return "number"
        return ""

    def prompt_hint(self) -> str:
        """Indice court à ajouter au prompt Whisper, ou chaîne vide."""
        if not self.tokens:
            return ""
        hints = [" ".join(self.tokens[-3:])]
        if self.plural:
            hints.append("pluriel à accorder")
        if self.feminine:
            hints.append("féminin")
        if self.sentence_start:
            hints.append("majuscule attendue")
        if self.tokens[-1].isupper():
            hints.append("acronyme ou majuscules : garder la casse")
        if self.special:
            hints.append(f"contexte {self.special} : ne pas corriger la casse")
        if self.space_rule:
            hints.append(self.space_rule)
        elif self.last_char in NO_SPACE_BEFORE:
            hints.append("pas d'espace avant la ponctuation")
        # Le prompt Whisper reste court même si plusieurs règles se cumulent.
        return (" Indice de contexte : " + " ; ".join(hints) + ".")[:220]

    def features(self) -> dict[str, object]:
        """Indices structurés pour le classement des hypothèses (signal faible)."""
        return {
            "plural": self.plural,
            "feminine": self.feminine,
            "sentence_start": self.sentence_start,
            "special": self.special,
            "last_char": self.last_char,
        }

    def preceding_char(self) -> str:
        """Dernier caractère non blanc à utiliser pour la typographie."""
        return self.last_char
