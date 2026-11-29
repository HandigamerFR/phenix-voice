"""Contrôle Windows : injection directe SendInput, Shadow Buffer, UI Automation et raccourcis.

Place dans le pipeline : couche système du bas niveau, consommée par le
contrôleur après arbitrage des intentions. Elle écrit le texte dicté dans la
fenêtre cible (`injector.py`), écoute les raccourcis clavier physiques
(`hotkeys.py`) et fournit les utilitaires d'accès aux fenêtres Windows.

Entrées : texte/intentions arbitrés et événements clavier/souris système.
Sorties : événements Win32 injectés (clavier, fenêtres) et rappels `on_*`
vers le contrôleur. Module Windows uniquement (import ctypes/win32).
"""
