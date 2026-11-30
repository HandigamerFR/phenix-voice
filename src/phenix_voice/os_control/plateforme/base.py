"""Interface commune des backends système (injection clavier, focus, fenêtre flottante).

Chaque plate-forme (Windows, macOS) fournit une sous-classe de :class:`BackendSysteme`.
La classe de base est elle-même un backend « inerte » : elle n'envoie rien et
sert de repli sur les systèmes non encore portés (Linux), pour que
l'application démarre quand même.

Une « cible » est un entier opaque désignant la fenêtre/application qui
reçoit la dictée : HWND sous Windows, PID de l'application active sous macOS.
"""

from __future__ import annotations

from typing import Any


class BackendSysteme:
    """Backend inerte : aucune injection, aucune cible (plate-forme non portée)."""

    nom: str = "inerte"

    def envoyer_texte(self, texte: str) -> dict:
        """Écrit `texte` à la position du curseur de l'application active ; renvoie des métriques."""
        return self._stats_inertes()

    def envoyer_retours_arriere(self, nombre: int) -> dict:
        """Efface `nombre` caractères (> 0) avant le curseur de l'application active."""
        return self._stats_inertes()

    def selectionner_vers_gauche(self, deplacements: int, longueur: int) -> dict:
        """Recule de `deplacements` caractères puis sélectionne `longueur` caractères (Maj+Gauche)."""
        return self._stats_inertes()

    def cible_premier_plan(self, exclure: int = 0) -> int:
        """Cible au premier plan, ou 0 si aucune / si c'est Phénix Voice lui-même (`exclure` = winId du HUD)."""
        return 0

    def activer_cible(self, cible: int) -> bool:
        """Redonne le premier plan à `cible` ; True si la cible est bien active ensuite."""
        return False

    def infos_premier_plan(self) -> tuple[int, str]:
        """(cible, titre) de l'application au premier plan ; `(0, "")` si indisponible."""
        return 0, ""

    def preparer_fenetre_flottante(self, widget: Any) -> None:
        """Rend la fenêtre Qt `widget` flottante et non activable (ne vole pas le focus)."""

    def autorisations_manquantes(self) -> list[str]:
        """Autorisations système manquantes, sous forme de messages lisibles (vide = tout est accordé)."""
        return []

    def _stats_inertes(self) -> dict:
        """Métriques d'un envoi impossible (aucun événement accepté)."""
        return {
            "events_requested": 0,
            "events_inserted": 0,
            "send_ok": False,
            "batch_count": 0,
            "batch_results": [],
            "send_path": self.nom,
        }
