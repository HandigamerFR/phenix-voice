"""Interface commune des backends système (injection clavier, focus, fenêtre flottante).

Chaque plate-forme (Windows, macOS) fournit une sous-classe de :class:`SystemBackend`.
La classe de base est elle-même un backend « inerte » : elle n'envoie rien et
sert de repli sur les systèmes non encore portés (Linux), pour que
l'application démarre quand même.

Une « cible » est un entier opaque désignant la fenêtre/application qui
reçoit la dictée : HWND sous Windows, PID de l'application active sous macOS.
"""

from __future__ import annotations

from typing import Any


class SystemBackend:
    """Backend inerte : aucune injection, aucune cible (plate-forme non portée)."""

    name: str = "inerte"

    def send_text(self, text: str) -> dict:
        """Écrit `text` à la position du curseur de l'application active ; renvoie des métriques."""
        return self._unavailable_stats()

    def send_backspaces(self, count: int) -> dict:
        """Efface `count` caractères (> 0) avant le curseur de l'application active."""
        return self._unavailable_stats()

    def select_left(self, movements: int, length: int) -> dict:
        """Recule de `movements` caractères puis sélectionne `length` caractères (Maj+Gauche)."""
        return self._unavailable_stats()

    def foreground_target(self, exclude: int = 0) -> int:
        """Cible au premier plan, ou 0 si aucune / si c'est Phénix Voice lui-même (`exclude` = winId du HUD)."""
        return 0

    def activate_target(self, target: int) -> bool:
        """Redonne le premier plan à `target` ; True si la cible est bien active ensuite."""
        return False

    def foreground_info(self) -> tuple[int, str]:
        """(cible, titre) de l'application au premier plan ; `(0, "")` si indisponible."""
        return 0, ""

    def prepare_floating_window(self, widget: Any) -> None:
        """Rend la fenêtre Qt `widget` flottante et non activable (ne vole pas le focus)."""

    def missing_permissions(self) -> list[str]:
        """Autorisations système manquantes, sous forme de messages lisibles (vide = tout est accordé)."""
        return []

    def _unavailable_stats(self) -> dict:
        """Métriques d'un envoi impossible (aucun événement accepté)."""
        return {
            "events_requested": 0,
            "events_inserted": 0,
            "send_ok": False,
            "batch_count": 0,
            "batch_results": [],
            "send_path": self.name,
        }
