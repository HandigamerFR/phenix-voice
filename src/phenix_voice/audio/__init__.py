"""Module de capture audio, détection d'activité vocale (Silero VAD) et empreintes acoustiques.

Place dans le pipeline : **étage 1** (« Capture, VAD & Court-Circuit
d'Empreintes Acoustiques ») — à l'entrée du pipeline, avant le moteur STT.

Entrées : flux microphone 16 kHz mono PCM.
Sorties : segments de parole validés et, si l'audio correspond fortement à une
empreinte enregistrée, la commande vitale reconnue (court-circuit vers
l'arbitrage, sans passer par le STT).

Sous-modules :
- ``capture``      : acquisition du périphérique d'entrée ;
- ``vad``          : Silero VAD (découpage temps réel par souffle) ;
- ``fingerprints`` : reconnaissance DTW des commandes vitales et lettres OTAN.
"""
