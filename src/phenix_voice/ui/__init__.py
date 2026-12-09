"""Interfaces graphiques PySide6 : HUD No-Focus et Phénix Studio.

Place dans le pipeline : couche présentation, pilotée par le contrôleur
(`main.py`) et ouverte depuis lui. Ce paquet ne contient aucune logique de
reconnaissance : il affiche l'état (HUD, correction, épellation) et renvoie les
actions utilisateur via des callbacks.

Modules :
- `hud.py` — barre HUD flottante + fenêtres de correction et d'épellation ;
- `calibration_studio.py` — Studio d'étalonnage (enregistrement, transcription
  GPU immédiate, apprentissage des règles phonétiques) ;
- `vocabulary_editor.py` — éditeur local des paires forme orale / forme écrite
  (issue #44).
Entrées : appels publics (signaux Qt émis depuis n'importe quel thread).
Sorties : callbacks `on_*` vers le contrôleur et mise à jour des widgets.
"""
