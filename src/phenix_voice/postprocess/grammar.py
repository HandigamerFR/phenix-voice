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
from dataclasses import dataclass
from typing import Protocol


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


class GrammalecteChecker:
    """Vérification locale via `pygrammalecte` (chargé paresseusement)."""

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
            issues.append(
                GrammarIssue(
                    start=int(getattr(msg, "start", 0) or 0),
                    end=int(getattr(msg, "end", 0) or 0),
                    message=str(getattr(msg, "message", "") or ""),
                    suggestions=suggestions,
                )
            )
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
