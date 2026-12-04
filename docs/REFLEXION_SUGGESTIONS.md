# Réflexion — qualité des suggestions de correction (chantier épineux)

> Point de départ (04/12) : l'utilisateur estime que la qualité des suggestions reste le principal écart avec Dragon. Hypothèse : notre heuristique de classement est faible. Ce document est une **piste de travail**, pas une décision.

## 1. Pourquoi le système actuel plafonne

Le pipeline produit des alternatives à partir des **seconds choix de jetons** du décodeur glouton (`stt/engine.py::build_alternatives`), puis les re-classe avec `plausibility.py` (score `0,55 acoustique + 0,45 heuristique` : mots répétés, liste de pseudo-mots, lettres isolées).

Limitations vues par un grammairien / phonéticien / prof de français :

- **Unité erronée** : on perturbe des *sous-mots*, pas des *mots* ni des *groupes*. « dicter » → « dictée » est une flexion, pas une substitution de jeton aléatoire.
- **Aucune syntaxe** : le classement ignore l'accord déterminant/nom (« une phrase dicter »), le temps, le genre, les homophones (`a`/`à`, `ou`/`où`, `ce`/`se`).
- **Règles d'accord hors contexte** : Lexique383 propose des formes réelles mais sans jugement de phrase (on les a limitées à 2).
- **Pas de modèle acoustique personnel pour la dictée** : le DTW ne protège que les commandes vitales et les lettres OTAN. La dysarthrie produit des confusions systématiques qui ne sont pas modélisées.
- **Whisper n'est pas un correcteur** : c'est un modèle de *transcription* ; un `initial_prompt` oriente des tokens, il ne vérifie pas la cohérence. La vérification doit rester dans un moteur de règles / un modèle de langue dédié.

## 2. Piste : générateurs spécialisés par type d'erreur

Avec l'utilisateur, construire d'abord une **taxonomie** à partir des corrections réellement validées (logs `replace_last_inject` + `raw_stt` + WAV) :

| Type d'erreur | Générateur envisagé |
|---|---|
| Homophone / accent (`a`/`à`, `ou`/`où`, `été`/`eté`) | Dictionnaire de paires minimales + formes Lexique383 |
| Flexion / accord (`une phrase dicter`) | Suggestions de règles Grammalecte + famille morphologique |
| Mot acoustiquement proche (voix fatiguée) | DTW sur les WAV de corrections + matrice de confusions personnelle (issue #5 étendue) |
| Mot inconnu / jargon | Dictionnaire personnel (déjà exempté du filtre lexical) |
| Ponctuation dictée | Règles existantes (déjà correctes) |

## 3. Piste : score unifié et apprentissage sans dérive

Remplacer le score heuristique par un `SuggestionScorer` combinant des_features explicites : probabilité acoustique, présence dans le **texte cible lu par UIA**, accord grammatical (Grammalecte), appartenance au lexique personnel, distance DTW aux corrections passées.

Les poids ne doivent changer **que sur validation explicite** de l'utilisateur (clic sur une suggestion) — jamais en aveugle, pour rester cohérent avec le garde-fou anti-dérive du projet.

## 4. Mesure, pas intuition

- Jeu de test : les 8 cas extraits par `tools/prepare_bench_cases.py` + nouveaux cas terrain étiquetés par type d'erreur.
- Métrique : **présence du bon mot dans le top-3** (`postprocess/suggestion_metrics.py`), pas le remplissage 9/9.
- Chaque modification du score doit être mesurée avant/après sur ce jeu, avec le même protocole.

## 5. Interface

Remplacer la grille 3×3 (choix qui débordent, retour 04/12) par une **liste pleine largeur**, avec badge d'origine (`[S]` STT, `[C]` combinaison, `[A]` accord, `[⇄]` symbole, `[D]` dictionnaire) et éventuellement une infobulle « pourquoi cette proposition ».

## Décision attendue

Ne rien coder tant que l'utilisateur n'a pas choisi la priorité entre : (a) taxonomie + générateurs morphologiques, (b) score unifié, (c) refonte UI liste.
