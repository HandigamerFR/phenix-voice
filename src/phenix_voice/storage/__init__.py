"""Stockage SQLite local : profils vocaux, règles, vocabulaire, échantillons audio et snapshots.

Place dans le pipeline : couche de persistance transversale, sous tous les
autres paquets — elle alimente le profil vocal (anti-dérive, snapshots de
restauration), le dictionnaire déterministe « Si tu entends A, écris B » et le
vocabulaire personnel.

Entrées : objets métier, règles et échantillons WAV du studio d'étalonnage.
Sorties : état conservé sur disque, rechargé au démarrage de l'application.
"""
