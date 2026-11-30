"""Contrôle système : injection clavier directe, Shadow Buffer et raccourcis.

Place dans le pipeline : couche système du bas niveau, consommée par le
contrôleur après arbitrage des intentions. Elle écrit le texte dicté dans la
fenêtre cible via le backend de `plateforme/` (Windows : `injector.py`
SendInput ; macOS : CGEvent Quartz) et écoute les raccourcis clavier
physiques (`hotkeys.py`).

Entrées : texte/intentions arbitrés et événements clavier/souris système.
Sorties : événements clavier injectés et rappels `on_*` vers le contrôleur.
Seuls `injector.py` et `plateforme/_win32.py` sont propres à Windows.
"""
