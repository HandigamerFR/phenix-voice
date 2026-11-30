"""Sélection du backend système selon la plate-forme (Windows, macOS, sinon inerte).

Le backend est chargé paresseusement au premier appel : importer
`phenix_voice` n'exécute ainsi aucun appel système (tests, outils, CI).
"""

from __future__ import annotations

import sys

from phenix_voice.os_control.plateforme.base import BackendSysteme

_backend: BackendSysteme | None = None


def _charger_backend() -> BackendSysteme:
    """Instancie le backend adapté à `sys.platform`."""
    if sys.platform == "win32":
        from phenix_voice.os_control.plateforme._win32 import BackendWin32

        return BackendWin32()
    if sys.platform == "darwin":
        from phenix_voice.os_control.plateforme._macos import BackendMacOS

        return BackendMacOS()
    print(f"[plateforme] {sys.platform} non porté : injection clavier désactivée")
    return BackendSysteme()


def backend_systeme() -> BackendSysteme:
    """Backend système partagé (créé au premier appel)."""
    global _backend
    if _backend is None:
        _backend = _charger_backend()
    return _backend


__all__ = ["BackendSysteme", "backend_systeme"]
