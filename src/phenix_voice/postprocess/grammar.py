"""Contrôle grammatical optionnel des textes dictés (issue #23, grammaire inter-souffles).

Phénix écrit un texte correct **dans** un souffle, mais un accord réparti sur
plusieurs souffles (« les conversation … sont terminée ») échappe au module
`agreement.py`. Ce module fournit une interface minimale : aucun moteur n'est imposé,
rien n'est appliqué automatiquement, tout est proposé à l'utilisateur.

Implémentation par défaut : `NoOpGrammarChecker` (aucune dépendance).
Implémentation optionnelle : `GrammalecteChecker`, qui utilise le paquet
`pygrammalecte` (wrapper BSD-3-Clause autour de Grammalecte GPLv3, 100 % local).
Installable avec `pip install -e ".[grammar]"`.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Any, Protocol

# Faux positif connu : accord de nombre après un numéral suivi de « fois »
# (« sept fois impossible » est correct — Grammalecte propose « impossibles »).
_NUMERAL_TIMES_RE = re.compile(
    r"\b(?:un|deux|trois|quatre|cinq|six|sept|huit|neuf|dix|onze|douze|plusieurs|\d+)\s+fois\b",
    re.IGNORECASE,
)


def _is_numeral_times_false_positive(text: str, issue: GrammarIssue) -> bool:
    """Vrai si l'alerte d'accord tombe sur un « N fois » (expression invariable)."""
    if "Accord de nombre" not in issue.message:
        return False
    window = text[max(0, issue.start - 20) : min(len(text), issue.end + 20)]
    return _NUMERAL_TIMES_RE.search(window) is not None


@dataclass(frozen=True)
class GrammarIssue:
    """Une erreur détectée dans le texte, avec ses propositions de correction."""

    start: int
    end: int
    message: str
    suggestions: tuple[str, ...]


class GrammarChecker(Protocol):
    """Interface commune : `check(texte) -> liste d'erreurs`."""

    def check(self, text: str) -> list[GrammarIssue]: ...


class NoOpGrammarChecker:
    """Implémentation par défaut : aucune vérification, aucune dépendance."""

    def check(self, text: str) -> list[GrammarIssue]:
        """Retourne toujours une liste vide."""
        return []

    def is_valid(self, word: str) -> bool:
        """Sans dictionnaire, aucun mot n'est rejeté."""
        return True


class GrammalecteChecker:
    """Vérification locale via `pygrammalecte` (chargé paresseusement)."""

    def __init__(self) -> None:
        self._speller: Any | None = None

    def _spell_suggestions(self, word: str) -> tuple[str, ...]:
        """Propose des formes réelles pour un mot inconnu (le wrapper désactive ces suggestions)."""
        try:
            if self._speller is None:
                import grammalecte

                self._speller = grammalecte.GrammarChecker("fr").getSpellChecker()
            first = next(iter(self._speller.suggest(word)), []) or []
            return tuple(s for s in first[:3] if isinstance(s, str) and s)
        except Exception:
            return ()

    def is_valid(self, word: str) -> bool:
        """Vrai si le mot est connu du dictionnaire français local."""
        try:
            if self._speller is None:
                import grammalecte

                self._speller = grammalecte.GrammarChecker("fr").getSpellChecker()
            return bool(self._speller.isValidToken(word))
        except Exception:
            return True  # pas de filtrage si le dictionnaire est indisponible

    def check(self, text: str) -> list[GrammarIssue]:
        """Retourne les erreurs grammaticales/orthographiques de `text` (ou [] si absent)."""
        if not text.strip():
            return []
        try:
            from pygrammalecte import grammalecte_text
        except ImportError:
            return []
        issues: list[GrammarIssue] = []
        for msg in grammalecte_text(text):
            suggestions = tuple(
                s for s in (getattr(msg, "suggestions", None) or ()) if isinstance(s, str) and s
            )
            if not suggestions:
                word = getattr(msg, "word", None)
                if isinstance(word, str) and word:
                    suggestions = self._spell_suggestions(word)
            issue = GrammarIssue(
                start=int(getattr(msg, "start", 0) or 0),
                end=int(getattr(msg, "end", 0) or 0),
                message=str(getattr(msg, "message", "") or ""),
                suggestions=suggestions,
            )
            if _is_numeral_times_false_positive(text, issue):
                continue
            issues.append(issue)
        return issues


def build_grammar_checker(enabled: bool | None = None) -> GrammarChecker:
    """Retourne le checker actif, désactivable avec `PHENIX_GRAMMAR=0`."""
    if enabled is False or os.environ.get("PHENIX_GRAMMAR", "1") == "0":
        return NoOpGrammarChecker()
    try:
        import pygrammalecte  # noqa: F401  -- simple test de disponibilité
    except ImportError:
        return NoOpGrammarChecker()
    return GrammalecteChecker()
