"""Post-processeur : règles déterministes A->B, ponctuation hybride et routage de commandes.

Sous-modules :
- ``agreement``    variantes d'accord grammatical (Lexique383) pour « Corriger ça » ;
- ``coherence``    cohérence inter-souffles (ponctuation dictée, casse, espaces) ;
- ``rules``        moteur de règles déterministes (« si tu entends A, écris B ») ;
- ``punctuation``  ponctuation hybride + routeur d'intentions ;
- ``plausibility`` arbitre de plausibilité contextuelle et acoustique ;
- ``symbols``      formes orales de symboles (« astérisque » → « * ») ;
- ``vocabulary_editor`` lecture consolidée et écriture du vocabulaire local (issue #44).
"""
