# Journal de Bord du Développement — Phénix Voice (`phenix-voice`)

> **Règle d'utilisation pour les agents IA** : Ce fichier est la mémoire chronologique complète du projet. À la fin de chaque session (ou à chaque étape clé franchie), ajoutez une nouvelle entrée datée détaillant : ce qui a été fait, les choix techniques ou ergonomiques retenus, les difficultés rencontrées/résolues et l'état exact laissé pour la session suivante. Mettez également à jour [`PROMPT_REPRISE.md`](./PROMPT_REPRISE.md) pour qu'il reflète le nouvel état courant.

---

### 78. Fuite restante dans l'expansion morphologique (20/12)

- La session d'application du 20/12 (01:36 → 01:37) s'est terminée par un `session_end` normal : les arrêts vus auparavant venaient des redémarrages du serveur d'exécution, pas d'un crash.
- Analyse des dictées du 19/12 23:27 faites avec la version corrigée : trois formes non françaises passaient encore — `Lauriée`, `Anecdotié`, `Maisets`. Cause : l'expansion `-er → -é/-és/-ée/-ées` s'appliquait à des **noms** ; `laurier` générait `lauriée`, qui devenait un mot autorisé.
- Correctif : `expand_french_forms()` accepte un validateur ; toutes les formes générées passent par `is_real_word()` avant d'entrer dans le trie. `laurier`, `anecdoter` et consorts ne produisent plus de pseudo-mots, tandis que `paramétrées` et `fermante` restent valides.
- Vérifié avec le vrai tokeniseur : `Vir`, `Devent`, `Épast`, `Évangélis`, `Enqu'être`, `Complét'emmenant`, `hypoters`, `soest`, `Lauriée`, `Anecdotié`, `Maisets` sont **bloqués** ; `hypothèses`, `paramétrées`, `fermante`, `parenthèse fermante`, `l'homme`, `diverses`, `virgule`, `aujourd'hui` restent **décodables**.
- Tests : 361 passés / 3 skippés, ruff vert. Aucune issue fermée avant test terrain.

### 77. Correction du décodage contraint et nettoyage du MFA à la source (19/12)

- Retour terrain après lancement : les mots inconnus n'avaient pas disparu, et des apostrophes apparaissaient au milieu de mots (`Enqu'être`, `Complét'emmenant`, `Complét'emmen`). Analyse du prototype : le masque autorisait la **fin de transcription** et les **séparateurs** même sur un mot inachevé — le décodeur pouvait donc s'arrêter sur un préfixe valide (`Vir` = préfixe de `viril`, `Épast` = `É` + `past`).
- Correctifs : fin de transcription et ponctuation uniquement sur un nœud terminal ; apostrophe retirée des coupures de mot (elle reste dans le trie pour `aujourd'hui`) ; token à espace initial traité comme début du mot suivant ; préfixe inconnu interdit de prolonger le mot ; élisions générales `l'/d'/qu'/j'/m'` devant voyelle ou `h` muet ; mots MFA filtrés par `is_real_word()`. Vérifié avec le vrai tokeniseur : bloqués `Vir`, `Devent`, `Épast`, `Évangélis`, `Enqu'être`, `Complét'emmenant`, `hypoters`, `soest` ; décodables `hypothèses`, `paramétrées`, `fermante`, `parenthèse fermante`, `l'homme`, `diverses`.
- **Déchets MFA à la source** : `corpus/french_mfa_ext.dict` vient du dictionnaire MFA générique (pas des dictées de l'utilisateur) : **36 032 mots retirés sur 105 752** — noms propres (`aadorf`, `aarhus`), mots étrangers, abréviations, marqueur `[bracketed]`. `tools/clean_mfa_dict.py` écrit `corpus/french_mfa_clean.dict` (71 076 lignes, ignoré par Git), que `homophones.py` utilise en priorité ; l'original sert de repli. Le vocabulaire personnel est conservé par `is_real_word()`.
- Note : la première instance lancée a été arrêtée par le timeout de 10 minutes de l'outil d'exécution, pas par un crash de l'application. À relancer sans limite.
- Tests : 360 passés / 3 skippés, ruff vert. Aucune issue fermée.

### 76. Prototype de décodage contraint au français (19/12)

- Nouvelle dictée terrain : des mots hors français continuent d'être écrits. Relevé dans `session_trace.jsonl` : `hypoters`, `Paramétrie`, `Vergul`, `Moyinie`, `Véril`, `firmante`, `fassir`, `phance` — tous refusés par `is_real_word()` **et** par le lexique strict, mais le mode strict reste opt-in : le filtre existe, il n'est simplement pas appliqué. Exemple 19:51:09 : « Par une tasse firmante », alors que `par une tasse fermante` figurait dans les hypothèses.
- L'utilisateur a choisi d'attaquer par le **décodage contraint** plutôt que par une moyenne acoustique ou l'activation immédiate du mode strict. Nuance consignée : Whisper moyenne déjà sur les tokens, ce qui manque est une contrainte sur le vocabulaire, pas une moyenne supplémentaire ; le moyennage aiderait plutôt à départager deux mots français. L'alignement audio/mot (#42) reste complémentaire pour la confiance par mot et les corrections paramétrées.
- Nouveau module `stt/french_constraint.py` : trie de suites de tokens BPE construit à partir des mots autorisés, masquage des logits à chaque étape de décodage (chemins greedy **et** beam). Repli explicite si un préfixe est inconnu, pour ne jamais casser la dictée. Sources : Lexique383, mots MFA, vocabulaire personnel (échappatoire pour les noms propres voulus), commandes/ponctuation dictée, familles d'accords, plus une expansion morphologique générale (`-er` → `-é/-és/-ée/-ées`, `-ant` → `-ante/-antes`) qui couvre « paramétrer → paramétrées » et « fermant → fermante » sans inventer « hypoters ».
- Branchement dans `stt/engine.py` derrière `PHENIX_CONSTRAIN_FRENCH=1` (opt-in, non activé par défaut). Coût mesuré : ~8 s de construction du trie pour 240 448 formes, une seule fois au démarrage.
- Validation avec le vrai tokeniseur local : **bloqués** `hypoters`, `Paramétrie`, `Vergul`, `firmante` ; **décodables** `hypothèses`, `paramétrées`, `fermante`, `parenthèse fermante`, `diverses`, `virgule`. 6 nouveaux tests, suite complète mode CI 358 passés / 3 skippés, ruff vert. Aucune issue fermée ; à valider sur le terrain avant activation par défaut.

### 75. Prototype : prior de fréquence + candidats phonétiques (19/12)

- À la demande de l'utilisateur, prototype local pour « comprendre » le contexte sans GPU ni réseau à l'exécution. Constat préalable : le modèle de langue local est **vide par défaut** (amorçage désactivé à cause de la quarantaine), la plausibilité est une liste codée en dur (score de base 0,85 pour tout), et le bon mot n'est souvent pas dans les hypothèses Whisper.
- Nouvelle ressource versionnée `src/phenix_voice/resources/french_frequencies.tsv` : **125 653 formes**, fréquences livres + sous-titres de Lexique383 (CC BY-SA 4.0, licence déjà dans le dépôt), générée par `tools/build_french_frequencies.py` depuis le TSV source de 25 Mo téléchargé à la compilation (non versionné). Aucune donnée personnelle, aucun export Dragon.
- Nouveau module `postprocess/phonetic_candidates.py` : la fréquence d'une hypothèse est celle de son **mot le plus rare** — une expression n'est crédible que si tous ses mots le sont (« verses » ≈ 1, « diverses » ≈ 27). Les candidats sont des mots réels dont la clé phonétique approximative est identique ou à une lettre près ; les garde-fous de `suggestion_scorer` sont réutilisés. Branchement dans `main.py` derrière `PHENIX_PHONETIC_RESCORE=1` (opt-in) : les candidats alimentent aussi la fenêtre « Corriger ça ».
- Banc texte `tools/bench_hypothesis_rescore.py` : **2/4 cas résolus** — les deux « Dix verses » deviennent « diverses ». Non résolus : « Dix verres » (expression plausible toute seule, il faut un vrai modèle de contexte — un corpus du XIXᵉ siècle testé ne contient même pas « requêtes ») et « Parandise firmante » (il faut rapprocher des **phrases de commande** connues, pas seulement des mots). Ces deux points restent à traiter, sans surapprentissage sur le cas.
- Tests : 5 nouveaux tests dont le repli sans ressource (CI) ; suite complète mode CI **352 passés / 3 skippés**, ruff vert. Aucune issue fermée ; prototype non activé par défaut avant test terrain.

### 74. Banc d'hypothèses : cas « dix verses » et faute de parenthèse (19/12)

- L'utilisateur a confirmé que « dix verses » devait être **« diverses »** (réponse à la question restée vide, donnée ensuite à l'oral). Confirmation du §73.
- Relevé dans `logs/session_trace.jsonl` (session `session_20261219_181219`) : 19:03:08 « Dix verses » (alts `dix vers / divers verses / divers vers`), 19:03:24 « Dix verres » (alts `dix verses / dix verts / divers verres / divers verts`), 19:03:27 « Dix verses » avec **`divers`** comme unique alternative (conf 0,98), et 19:04:44 « Parandise firmante » (la faute dans la parenthèse signalée par l'utilisateur). Les WAV existent dans `user_data/session_audio/`.
- `tests/fixtures/hypothesis_cases.json` consigne ces 4 cas avec les alternatives **réellement journalisées**, le brut, la confiance et une note distinguant l'attendu confirmé de l'attendu déduit du contexte. Aucune donnée personnelle n'est versionnée : seuls les noms de fichiers sont référencés, les WAV restent locaux.
- `tools/bench_suggestions.py` accepte `--cases` : il charge le fichier, ignore les WAV absents et applique un prompt par cas. Exemple : `python tools/bench_suggestions.py --cases tests/fixtures/hypothesis_cases.json --beam`.
- Commentaire ajouté à l'issue #39 avec le tableau des 4 cas ; le plus instructif est 19:03:27 : l'alternative « divers » existait déjà dans le beam mais n'a pas été retenue — le problème vient du classement des hypothèses, pas seulement du garde-fou texte.
- Suite complète mode CI : 347 passés / 3 skippés ; ruff vert. Aucune issue fermée avant test terrain.

### 73. Issue #48 — compilation SQLite du vocabulaire (19/12)

- À la demande de l'utilisateur, issue #48 ouverte sous #38 : garder les fichiers texte comme source de vérité lisible/versionnable, puis compiler une base SQLite avec `sqlite3` (stdlib) pour des requêtes structurées et le multilingue. Schéma proposé `words(word, lang, oral, source)`, index + FTS5, API avec repli texte, aucune donnée personnelle versionnée, reconstruction reproductible en CI.
- Aucun code modifié sur ce point. L'exemple de dictée « dix verses » reste à préciser par l'utilisateur (mot attendu non confirmé) avant d'être ajouté au banc d'hypothèses.

### 72. Base française versionnée et garde-fou sur les mots inexistants (19/12)

- Décision de l'utilisateur : ne pas publier la liste extraite de Dragon, mais reconstruire une base commune à partir de ressources générales. `tools/build_french_lexicon.py` génère `src/phenix_voice/resources/french_lexicon.txt` (**61 090 mots**) depuis `lexique_accords.tsv` (Lexique383, CC BY-SA 4.0), `french_common_words.txt` et `pluriels_irreguliers.txt`. Aucune donnée de `user_data/`, aucun export Dragon, aucun MFA dérivé.
- Cette base est maintenant utilisée par `strict_lexicon` et `homophones.is_real_word()` en plus des mots courants, donc disponible en CI.
- Garde-fou : `symbols._heard_form_allowed()` refuse toute forme orale qui n'est pas un mot réel pour `add()`, `set_pair()` et `update()` — `Bergune`, `poin`, `Pouin` sont refusés. La paire `Bergune → ,` a été retirée du dictionnaire personnel (sauvegarde `user_data/spoken_forms.backup_20261219_184927.json`) ; seule `virgule → ,` reste.
- Tests : 19 `symbols`, 15 éditeur, base française dédiée verts ; suite complète mode CI 347 passés / 3 skippés. Aucune issue fermée.

### 71. Fragment minimal pour les corrections de ponctuation (19/12)

- Retour utilisateur : la première entrée de `spoken_forms.json` enregistrait toute la phrase (« Je teste … Bergune. » → « Je teste … application, ») alors que seul le signe changeait. Les mots inchangés ne doivent pas apparaître comme corrigés.
- Correctif dans `symbols.py` : l'alignement préfixe/suffixe conserve désormais la ponctuation (auparavant `command_keys()` la retirait, ce qui masquait le changement). Quand un seul signe diffère, `split_spoken_fragment()` retourne `(ancien signe, nouveau signe)` ; `SpokenFormStore.add()` accepte ces paires courtes, `apply()` les applique en fin d'énoncé, et `set_pair()`/l'éditeur gardent la paire exacte quand l'utilisateur saisit volontairement une forme orale.
- Exemple terrain : « … Bergune. » → « … application, » donne maintenant `.` → `,`.
- 18 tests `symbols`, 15 tests éditeur verts ; suite complète mode CI 344 passés / 3 skippés.
- Après plusieurs allers-retours, décision finale : `Bergune` est une hallucination Whisper et **ne doit jamais devenir une clé du dictionnaire** ; seule la paire `virgule` → `,` reste (sauvegardes `...backup_20261219_183620.json` et `...backup_20261219_184927.json`).
- Garde-fou ajouté dans `symbols.py` : `_heard_form_allowed()` refuse toute forme orale qui n'est pas un mot réel (`is_real_word()`, en tenant compte des expressions et de la ponctuation), pour `add()`, `set_pair()` et `update()`. Un test dédié vérifie le refus de « Bergune », « poin » et « Pouin ». Aucune donnée utilisateur n'est versionnée.

### 70. Éditeur de vocabulaire : dictionnaire par défaut, pas historique (19/12)

- Retour utilisateur après reprise : l'éditeur montrait des **tronçons de phrases dictées** au lieu d'un dictionnaire. Vérification : aucun fichier journal (`logs/*.jsonl`) n'est lu ; la source était `learned_rules.json` — 941 `utterance_rules` du type « il faisait ça → Effacer ça », issues des corrections validées — fusionnées avec les formes personnelles et les listes importées.
- Correctif : `VocabularyEditor.entries()` ne retourne par défaut que `spoken_forms.json` (paires modifiables). Les règles apprises et les vocabulaires de référence ne sont inclus que via `include_learned` / `include_reference` sur demande. Titre de la fenêtre : « Dictionnaire local ».
- Validation : 15 tests de l'éditeur verts, suite complète en mode CI 343 passés / 3 skippés, ruff vert. Aucune issue fermée.

### 69. Fil d'accueil des Discussions (10/12)

- Discussion **#47** créée dans la catégorie Announcements : « Bienvenue — point d'entrée pour les contributeurs ». Elle résume le projet (100 % local, AMD sans CUDA, GPLv3, < 25 % terminé), les fichiers de départ, les six catégories du forum, les vérifications avant PR (rebase, pytest en mode CI, ruff), la règle « aucune issue fermée avant test terrain » et l'interdiction de publier des données personnelles.
- L'épinglage n'est pas disponible via l'API GraphQL (`pinDiscussion` n'existe pas) : à faire manuellement dans l'interface GitHub si l'utilisateur le souhaite.

### 68. Merge de la PR #45 — éditeur de vocabulaire local (10/12)

- La PR #45 de TheNinoDev (issue #44) a été mergée dans `main` : `c9ceb57`. Elle apporte l'éditeur local des formes orales/écrites, le bouton HUD « 📖 Vocabulaire », le champ forme orale libre dans la fenêtre de correction, l'import XML Dragon défensif et l'invalidation immédiate des caches.
- Suite à un échange croisé, le commentaire redondant laissé sur la PR a été supprimé et remplacé par un court mot d'excuse ; l'auteur de la PR avait déjà fusionné `main` dans sa branche. Nouvelle CI verte sur Python 3.11 et 3.12 avant merge.
- **Précision 10/12** : l'auteur de la PR est `TheNinoDev` (fork `TheNinoDev/phenix-voice`), pas Mathieu du forum (fork `ilti4242/phenix-voice`). La confusion a été corrigée publiquement sur la PR et dans la discussion #47.
- Vérification locale après merge : 13/13 tests de l'éditeur verts. Aucune donnée personnelle publiée : les listes réelles restent dans `user_data/` (ignoré), la base commune est versionnée dans `resources/`.

### 67. Enquête Quality Gate rouge et correction des tests flaky (10/12)

- Constat : la CI est rouge sur la plupart de nos pushes depuis le 08/12, alors que ruff passe systématiquement. Les logs `gh run view --log-failed` montrent deux échecs **non déterministes**, qui passent isolément : `test_strict_lexicon::test_mots_inconnus_sont_signales` (`et` inconnu) et `test_async_logging::test_fenetre_avant_mise_en_cache_et_etape_synchrone` (`dispatch` absent 3 fois sur 5).
- Causes : (1) un test simulant l'absence du dictionnaire MFA vide le cache partagé, et le lexique strict reconstruit ensuite sans MFA — `refresh()` vide maintenant aussi les caches MFA/Dragon, et le test force un refresh ; (2) `AsyncWriter.write_jsonl_now()` (thread GUI/STT) et le writer asynchrone écrivaient le même fichier sans verrou — ajout d'un `threading.Lock` dans `AsyncWriter`, y compris à la fermeture.
- La PR #45 de TheNinoDev (issue #44) n'a aucun check CI car elle vient d'un fork : approbation des workflows requise. Son code est propre (ruff, 13 tests) et fusionne sans conflit avec `main`.
- Règle rappelée par l'utilisateur : on ne peut pas exiger des contributeurs des tests que nos propres pushes ne passent pas. Correction committée ici pour rétablir la Quality Gate.

### 66. Retour de test 09/12 : « vergule » sans hypothèse, faux positif « Effacer ça » (09/12 soir)

- **Fichier** : `Dicté de test.txt` relu (procédure d'enregistrements réguliers pour pouvoir revenir en arrière). Journaux : à 17:46:53 « Éffasez ça ! » a déclenché `scratch_last` (faux positif connu #28) ; à 17:47:22 « Vergule demande-moi » a été injecté avec **`alternatives: []`**.
- **Cause** : le générateur d'hypothèses ne savait traiter que les mots présents dans le dictionnaire MFA ; un mot inexistant n'a donc aucune clé phonémique et aucune variante.
- **Correctif (#39)** : `homophones.closest_known_form()` applique le rabattement général déjà utilisé en mode strict (même initiale, longueur ±1, distance ≤1, sonorité, marge) ; une passe dédiée aux mots inconnus précède les familles génériques dans `homophone_variants()`. « Vergule demande-moi » propose maintenant « Virgule demande-moi » en premier.
- Autres points notés : suggestion d'infinitif manquante pour « corriger » (Lemme Lexique383), suggestions Grammalecte à côté (« retourmais → retournais », « Brefce → Brefs »), bouton forme orale renommé (#44), qualité des hypothèses « peut-être légèrement améliorée », test arrêté là.
- **Précision utilisateur** : « s'est point » devait donner « c'est. » — le mot dicté « point » est la ponctuation, pas le mot écrit. Deux défauts trouvés : (1) les formes apostrophiées étaient découpées en « s' » + « est », donc « c'est » ne pouvait pas être proposé ; (2) le MFA contient des déchets comme « soest », proposés comme hypothèses. Correctifs généraux : passe dédiée aux mots entiers apostrophiés, `is_real_word()` qui filtre par vocabulaire personnel/Dragon/Lexique383/Grammalecte (en coupant « c'est » en « c » + « est »), et bonus pour les mots de ponctuation dictée. « s'est point » propose maintenant « c'est point » en premier, sans « soest ».
- **Cache** : `strict_lexicon.refresh()` vide aussi les caches MFA/Dragon (un test simulant l'absence du MFA pouvait sinon empoisonner le lexique strict).
- 43 tests ciblés verts, ruff vert. Aucune suite complète lancée. Aucune issue fermée.

### 65. Première tranche de #39 : indices de contexte dans le score des hypothèses (09/12)

- Décision de l'utilisateur : attaquer d'abord les **souffles complets** (#39/#40) avant le découpage mot/audio (#42), en préparant dès maintenant des hypothèses à offsets caractère pour ne pas réécrire plus tard.
- Implémentation : `ContextMemory.features()` expose `plural`, `feminine`, `sentence_start`, `special`, `last_char`. `score_candidate()` et `rank_alternatives()` acceptent `context_features` et appliquent un **bonus faible** (+0,03 pluriel, +0,02 féminin) ; `main.py` transmet les indices. Le texte injecté n'est pas modifié : seul l'ordre des propositions affichées change.
- 22 tests ciblés verts, ruff vert. Aucune suite complète lancée. Aucune issue fermée.

### 64. Sous-tâche #44 — éditeur de vocabulaire local (09/12)

- L'utilisateur signale qu'il ne peut plus attribuer de forme orale : le bouton existe toujours mais a été renommé « ➕ Ajouter au vocabulaire », et son handler lie le dernier segment dicté au champ, sans saisie libre ni segment récent.
- Comparaison avec l'éditeur Dragon (tableau Forme écrite / Forme orale) : hypothèse que la prononciation par défaut vient de l'orthographe + première correction, ce qui correspond à notre modèle `spoken_forms.json` + MFA.
- **Issue #44 créée** sous #38 : éditeur local des paires orale→écrite (sans copier l'interface Dragon), visibilité des formes importées de Dragon et de l'OCR, rafraîchissement immédiat des caches, lien avec l'alignement mot/audio (#42). Aucun code modifié.

### 63. Issue mère #38 et sous-tâches #39-#43 du chantier cœur (09/12)

- **Demande** : regrouper le gros chantier en une issue avec des sous-tâches : hypothèses en dictée directe, propositions de correction, commandes de navigation/édition (liste non exhaustive), suggestions pour corrections paramétrées, critères de validation.
- **Recherche** : aide Dragon locale consultée (`Content\\Correction`, `Content\\WorkingWithText`) — menu numéroté avec « Choisir N », « Épeler ça », « Rejouer ça », « Tout en maj », « Ajouter ça au vocabulaire », « Désélectionner ça », « Faire de ça une commande », limite 70 caractères ; commandes « Insérer avant/après », « Reprendre à », « Retour arrière <2-20> », « Effacer les <2-20> caractères/mots/lignes/paragraphes suivants/précédents/derniers », occurrences numérotées.
- **Issues créées** : #38 (mère), #39 (hypothèses contextuelles), #40 (propositions de correction), #41 (navigation/édition), #42 (suggestions par mot via alignement MFA), #43 (banc et critères). Règle rappelée : aucune donnée validée avec l'ancien système pour l'apprentissage ; ne pas fermer avant test terrain. Aucun code modifié.

### 62. Issue #37 — micro fine-tuning incrémental (09/12)

- L'utilisateur confirme que l'enregistrement des corrections ne suffit pas : il faut lancer le tuning séparément, et il veut pouvoir faire un **micro-tuning** optionnel plutôt qu'un gros d'un coup, tout en gardant le gros possible.
- Constat : `tools/lora_train.py` sait limiter (`--steps`, `--limit`, `--lr`) mais repart toujours du modèle de base ; aucun `--init-adapter`, et `stt/engine.py` ne charge pas d'adaptateur LoRA.
- **Issue #37 ouverte** : manifeste propre fait uniquement des nouvelles corrections fiables, `--init-adapter`, dossiers versionnés, banc de comparaison avant activation, retour arrière, chargement derrière option CLI, aucun tuning automatique. Aucun code modifié sur ce point.

### 61. Quarantaine des corrections validées avec l'ancien système (08/12 soir)

- **Demande** : l'utilisateur a dû valider une correction fausse pour avancer ; les corrections acceptées jusqu'ici ne reflètent donc pas forcément son intention. Il ne veut pas qu'elles alimentent un futur fine-tuning, et veut repartir de zéro après amélioration du système de correction. Un premier fine-tuning manuel avait pourtant rendu la reconnaissance acceptable, mais il ne peut plus corriger chaque erreur à la main.
- **Mesure conservatoire** : `tools/quarantine_validated_corrections.py` déplace **221 fichiers** (`corrections_log.jsonl` + WAV + `language_model.json`) dans `user_data/corrections_learned/quarantine_20261208_175406/` et `language_model.quarantine_*.json`. Rien n'est supprimé, tout est réversible.
- **Barrière logique** : apprentissage désactivé par défaut (`_learn_on_correction = PHENIX_LEARN_ON_CORRECTION=1`) et ouverture de la correction ne le réactive plus. `validated_sentences()` n'ensemence plus le modèle, `load_choice_frequencies()` renvoie un compteur vide et `_save_learned_correction_sample()` / `_observe_validated()` ne font rien, sauf `PHENIX_USE_VALIDATED_CORRECTIONS=1`. Les validations actuelles ne polluent donc plus rien.
- **Validation** : 42 tests ciblés verts (dont défaut désactivé), ruff vert. Aucune suite complète lancée. Aucune issue fermée.

### 60. Curseur après remplacement UIA et correction forcing une fausse validation (08/12 soir)

- **Retour terrain** : après la première correction, le curseur revenait au début de la phrase. Le journal confirme un `uia_replacement_applied` à 17:00:09 : `ValuePattern.SetValue()` reconstruisait tout le document et remettait le curseur à zéro. L'utilisateur a aussi dû valider une correction fausse pour pouvoir avancer après un échec de « Corriger X » (le dernier événement exploitable est un `scratch` « Effacer ça » à 17:37:55, puis un clic).
- **Correctif** : `TargetReader._replace_impl()` ne fait plus de `SetValue`. Il sélectionne la plage via TextPattern puis envoie les caractères avec `SendInput` : la mise en forme est conservée et le curseur reste après le texte inséré. Test adapté : on vérifie les événements envoyés et que `SetValue` n'est plus appelé.
- **Reste ouvert** : l'échec de « Corriger X » qui oblige à valider une fausse correction n'est pas encore reproduit de façon déterministe (pas de `correction_target_found` correspondant dans le journal). À re-tester au terrain. 40 tests ciblés verts, ruff vert. Aucune suite complète lancée. Aucune issue fermée.

### 59. Mode strict opt-in et issue #36 (08/12)

- **Demande** : quand le vocabulaire sera fiable, Phénix ne doit plus jamais écrire de mot sans queue ni tête : au pire rien n'est écrit, et le mode épellation ajoute le nouveau mot au dictionnaire.
- **Etat des lieux** : mesure sur 10 539 mots de `session_trace.jsonl` — **5,74 % d'occurrences inconnues** (605), surtout commandes (`effacez`, `corrigez`), erreurs STT (`vergule`, `fassez`) et bruit (`cough`). Le mode strict n'est donc pas active par defaut.
- **Implementation** : `postprocess/strict_lexicon.py` réunit Dragon nettoyé + MFA + Lexique383 + personnel + vocabulaire des commandes. Sous `--strict-dict`, un mot inconnu déclenche d'abord un **rabattement général** (`best_replacement()`) : même initiale, longueur ±1, distance ≤1, pondération par proximité phonétique et origine (personnel/commande > Dragon > lexique), marge nette exigée sur le deuxième candidat — aucun cas particulier codé en dur. `vergule → virgule`, `corrisez → corrigez`, mais `sangnt` reste ambigu et est rejeté. Événements `lexicon_repaired` / `lexicon_rejected`. Alternatives inconnues filtrées ; commandes vitales exemptées ; `refresh()` recharge les caches après épellation/correction validée.
- **Issue #36** ouverte pour la specification complete et les criteres de sortie (< 0,5 % d'inconnus, 660 entrees suspectes a verifier, tests terrain). Aucune suite complete lancee. Aucune issue fermee.

### 58. Extraction du vocabulaire global Dragon par capture + OCR local (08/12)

- **Demande** : l'utilisateur insiste pour obtenir le vocabulaire global affiché par l'éditeur Dragon, y compris les formes orales. L'UIA ne expose pas les éléments de la liste (`ListBox` owner-drawn, `LB_GETCOUNT = 0`), mais une capture montre un tableau lisible **Forme écrite / Forme orale**.
- **Outil** : `tools/capture_dragon_vocab.py` — capture Win32 de la zone de liste, OCR **local** (`rapidocr_onnxruntime`, aucun envoi d'image), appariement des deux colonnes par coordonnée y, défilement par molette uniquement (aucun clic/frappe), sauvegarde tous les 50 pages dans `user_data/dragon_vocab_editor.json` (ignoré par Git), reprise possible après interruption. Première passe perdue faute de checkpoint ; script corrigé puis relancé.
- **Résultat** : **77 969 paires** en ~4 850 pages (fichier 5,7 Mo), 73 916 formes écrites uniques. `tools/clean_dragon_vocab.py` croise l'OCR avec MFA/Lexique383/vocabulaire personnel : espaces parasites réparés, lettres doublées corrigées, **660 entrées suspectes signalées** (pas supprimées), 70 900 formes propres normalisées dans `user_data/dragon_vocab_clean.json`.
- **Branchement prudent** : `postprocess/dragon_vocab.py` expose `is_known_word()` / `unknown_words()` ; `suggestion_scorer.score_candidate()` considère un mot connu de Dragon comme valide même si Grammalecte l'ignore. Ce n'est **pas** un filtre dur : l'échantillon montre des trous (« dragon », « écrit » absents de la capture), donc aucun mot n'est effacé sur cette seule base.
- **Validation** : 12 tests ciblés verts (OCR UTF-16, réparation, normalisation, suspects exclus), ruff vert. Aucune suite complète lancée. Aucune issue fermée.
- **Validation** : outil commité (`7e5fb42`), ruff vert. Aucune suite complète lancée. Aucune issue fermée.

### 57. Vocabulaire Dragon : export global `.Top` examiné, liste personnelle importée (08/12)

- **Demande** : l'utilisateur veut le vocabulaire **global** Dragon pour contraindre Whisper. Fichiers déposés dans Documents : `Général_-_BestMatch_Plus.Top` (42 631 168 octets), `.tog`, `.toi`, `.tot` (en-tête `DFILE v10`) et `.toc` (`dispatch.voc=42635623`). Ce sont des paquets binaires de vocabulaire pour l'outil de distribution Dragon — ni `bonjour`, ni `test` n'y apparaissent en ASCII/UTF-8/UTF-16. Le format est propriétaire/compacté ; on ne le redistribue pas et on ne le désassemble pas. L'aide locale confirme que seul l'export **« liste de mots et expressions personnalisés »** donne du TXT/XML lisible.
- **Export personnel** : `Documents\expressions personnelles.xml` (XML UTF-16 avec BOM, 53 `<Word name="…">`, aucune propriété Écrit/Oral renseignée). Nouvel outil `tools/import_dragon_vocab.py` : détection BOM UTF-16/UTF-8, extraction des noms, aperçu par défaut, écriture avec `--apply` dans `user_data/dragon_vocab.json` (dossier ignoré par Git). 53 mots importés. `load_personal_vocabulary()` lit ce fichier : ces mots sont désormais protégés de Grammalecte et du filtre dictionnaire, sans forme orale inventée.
- **Limite** : le vocabulaire global compilé reste indisponible pour Whisper ; on s'appuie sur Lexique383 + MFA pour le français général. 34 tests ciblés verts, ruff vert. **Aucune suite complète lancée**. Aucune issue fermée.

### 56. Enquête CI et quatre correctifs de vocabulaire/correction (08/12)

- **CI rouge alors que les tests locaux étaient verts** : `gh run view --log-failed` montre deux causes. (1) `test_pluriels_irreguliers` échoue sur « chevaux » car `corpus/french_mfa_ext.dict` est **ignoré par Git** : absent en CI, le croisement Lexique383/MFA ne connaît que les `-s`. (2) Trois tests DirectML lèvent `ONNXRuntimeError` : la variable `PHENIX_SKIP_HARDWARE=1` était positionnée dans le workflow mais **aucun test ne la lisait** (commentaire du workflow erroné).
- **Correctifs CI** : ressource versionnée `src/phenix_voice/resources/pluriels_irreguliers.txt` (cheval/chevaux, eau/eaux, bijou/bijoux, journal/journaux…) chargée par `_known_plural_forms()` ; `shared_engine` est skippé quand `PHENIX_SKIP_HARDWARE=1`. Vérifié : `PHENIX_SKIP_HARDWARE=1 pytest test_phase1/2` → 10 passed, 3 skipped ; test dédié simulant l'absence du MFA au terrain.
- **Quatre correctifs demandés** : (1) recherche phonétique **approchée** (`rough_phone_key`, `phonetic_distance`, `similar_sounding`) dans le ShadowBuffer et via `TargetReader.find_phonetic()` dans le document — « vergule » trouve « virgule », « vitement » trouve sa forme réelle ; (2) bouton **Refuser** toujours actif (seul « Appliquer » grammatical est désactivé quand le champ est sale) ; (3) bouton relibellé **« ➕ Ajouter au vocabulaire »** (le handler existant `add_spoken_form_from_correction` est connecté) ; (4) un clic sur une correction grammaticale **propose maintenant dans le champ** (`grammar_proposed`, `_pending_correction_count`) au lieu d'appliquer directement — la validation applique les bons souffles.
- **Vocabulaire personnel** : `whisper` ajouté aux mots techniques ; `_grammar_fixes()` ignore toute suggestion dont le mot est dans le vocabulaire personnel. L'alignement mot↔morceau de WAV (éditeur de vocabulaire façon Dragon) reste un chantier à part : nécessite un alignement forcé MFA par mot, non implémenté ici.
- **Validation** : 58 tests ciblés verts (CI simulée incluse), ruff vert. **Aucune suite complète lancée** (consigne utilisateur). Aucune issue fermée.

### 55. « Nouveau paragraphe » sans envoyer le message dans les chats (06/12 nuit)

- **Demande** : dans le chat OpenCode, `Entrée` valide/envoie le message ; l'utilisateur veut insérer un retour chariot sans l'envoi.
- **Implémentation** : `injector.py` ajoute `VK_SHIFT`, `CHAT_WINDOW_CLASSES` (`Chrome_WidgetWin_1/0`, `MozillaWindowClass`), `is_chat_window_class()` et `_make_shift_enter_events()` (Maj↓, Entrée↓, Entrée↑, Maj↑). `ShadowBuffer._send_text()` utilise ces événements pour `\n` uniquement sur une classe de chat, et force le chemin SendInput pour ces fenêtres ; l'Éditeur classique garde `Entrée` simple. Statistique `newline_mode` ajoutée au journal, aide mise à jour.
- **Validation** : 41 tests ciblés verts (dont chat vs Scintilla, 4 événements Maj+Entrée, non-régression des remplacements), ruff vert. **Aucune suite complète** (consigne utilisateur). À tester au terrain.

### 54. Duplication par « Corriger X » et écrasement du message par la grammaire : même défaut de remplacement (06/12 nuit)

- **Retour utilisateur** : deux messages dictés ; le premier effacé ; le second « quasiment effacé » après application d'un segment puis acceptation d'une correction grammaticale, avec duplication du début du message.
- **Diagnostic journaux** : 17:38:28 `replace_last_n` **removed=1** mais `text` = tout le message (duplication). 17:33:27 suggestion « car → , car » → `removed=8`, `count=8`, `text` = les 8 souffles concaténés (texte écrasé). Cause commune : on construisait le texte corrigé depuis `context` = la phrase entière, tandis que `replace_last_n()` n'effaçait qu'un sous-ensemble de souffles ; ou bien on effacait 8 souffles du ShadowBuffer alors que l'utilisateur avait tapé du texte entre eux, perdu à la réinjection.
- **Correctif structurel** (`services/correction.py`) : `_tail_replacement(segments, start, end, replacement)` calcule le **plus petit suffixe de souffles** contenant la plage visée et renvoie `(count, prefix, suffix)` ; le texte injecté est toujours `prefix + nouveau + suffix`, donc exactement la queue effacée. Appliqué à `correct_target()` (repli ShadowBuffer, y compris phonétique) et à `_grammar_fixes()` (plus de réécriture de toute la phrase). `_perform_replacement()` utilise le triplet mémorisé au lieu de `context.replace(old_target, …)`.
- **Validation** : 32 tests ciblés verts (dont « pas de double message », grammaire sur le premier souffle, remplacement exact), ruff vert. **Aucune suite complète** (consigne utilisateur). Le point « nouveau paragraphe = Maj+Entrée pour ne pas envoyer dans les chats » reste noté, non implémenté. Aucune issue fermée.

### 53. RACINE du blocage de « Corriger ça » trouvée par capture de pile (06/12 nuit)

- **Enquête** : l'utilisateur a laissé le processus bloqué en place (PID 18624). `py-spy dump --pid 18624 --nonblocking` (capture conservée dans `C:\Users\laure\AppData\Local\Temp\opencode\pyspy_stuck.txt`) montre le thread `PhenixSTTWorker` dans :
  `_is_own_window()` → `_remember_correction_target()` → `open_correction_for_last()` → `_handle_open_correction()` → `dispatch_intent()`.
- **Cause réelle** : `_is_own_window()` appelait `hud.winId()`, `correction_window.winId()` et `spelling_window.winId()` **depuis le thread STT**. Un appel Qt cross-thread attend le thread GUI sans garantie de retour. C'est pour cela que « Corriger X » fonctionnait : `correct_target()` n'appelle pas `_remember_correction_target()`. Les correctifs précédents (journal, UIA, TTL) traitaient des symptômes différents ou des points d'arrêt illusoires (logs asynchrones).
- **Correctif structurel** : `PhenixHUD.own_hwnds()` calcule les trois HWND une fois dans le thread GUI ; `_refresh_window_cache()` (appelé au démarrage et par le timer watchdog, donc GUI) alimente `_own_hwnds`, `_foreground_hwnd`, `_foreground_title` et le cache du logger. Le thread STT ne lit plus que des entiers : `_is_own_window` est une comparaison d'ensemble, `_remember_correction_target` et `_update_reader_target_from_foreground` ne font plus aucun appel Win32/Qt. Aucun `winId()` ni `GetForegroundWindow()` depuis le worker.
- **Validation** : 37 tests ciblés verts (dont un test qui échoue explicitement si `winId`/`GetForegroundWindow` sont appelés depuis le STT), smoke HUD offscreen, ruff vert. **Aucune suite complète** (consigne utilisateur). À tester au terrain ; aucune issue fermée.

### 52. Sixième blocage 06/12 (17:07) — appel Win32 à chaque événement de log (06/12 nuit)

- **Signalement** : « Même chose que précédemment » — la dictée passe, « Corriger ça » bloque encore. Processus **17240/8420** tués.
- **Analyse** : les blocages successifs tombaient toujours sur un `log_action()` différent (selon l'étape atteinte). Or `InjectionTraceLogger.log_action()` appelait `GetForegroundWindow`/`GetWindowTextW` sur la fenêtre cible pour **chaque** événement (6+ par souffle). Sur une fenêtre Chromium occupée, cet appel Win32 peut bloquer le thread STT — ce qui explique que le point d'arrêt se déplace d'un test à l'autre. Les étapes étant écrites de façon asynchrone, la dernière ligne visible après un kill n'était pas fiable.
- **Correctifs** : `_foreground_cached()` met le couple (HWND, titre) en cache **5 s** ; `log_action_now()` écrit une ligne **synchroniquement, sans appel Win32**, et `_stage()` l'utilise — la dernière étape survivra à un kill. 20 appels de log ne produisent plus qu'un seul appel Win32.
- **Validation** : 18 tests ciblés verts, ruff vert. **Aucune suite complète lancée** : l'utilisateur a demandé de l'arrêter tant que ce bug n'est pas réglé. Aucune issue fermée.

### 51. Cinquième blocage 06/12 (17:02) — relecture du journal à chaque souffle

- **Signalement** : « Je tente une correction immédiatement après ce souffle. » dicté normalement, puis « Corriger ça » bloque encore. Processus **18816/11088** tués.
- **Diagnostic** : les étapes fines passent `hallucination_raw/arb/checked`, puis s'arrêtent **avant `scoring_loaded`** : blocage dans `load_personal_vocabulary()` ou `load_choice_frequencies()`. Cause identifiée pour le second : le cache clé `(mtime, taille)` était invalidé à chaque `stt_stage` (chaque événement modifie le journal), donc le fichier de ~5 Mo était relu et reparsé à chaque souffle.
- **Correctifs** : `load_choice_frequencies()` passe à un **cache TTL de 30 s** (une correction validée est prise en compte au plus tard 30 s après) ; `load_personal_vocabulary()` reçoit le même cache TTL. Tests adaptés pour simuler l'expiration.
- **Validation** : 20 tests ciblés verts, ruff vert. Suite complète en cours. Aucune issue fermée.

### 50. Quatrième blocage 06/12 (16:56) — filtre anti-hallucination saturé par un texte STT trop long

- **Signalement** : « Ok », « Viens, Guille ! » dictés sans incident ; le souffle suivant (« Corriger ça » pour insérer une virgule) bloque à nouveau. Processus **15628/10088** tués.
- **Diagnostic** : les étapes fines montrent `segment_start → target_read → transcribed → arbitrated`, puis **plus aucun `hallucination_checked`** : le blocage est dans `is_hallucination()` (normalisation NFKD + regex sur toute la chaîne). Hypothèse : Whisper a produit un texte de répétition très long sur cette commande.
- **Correctifs** : `hallucination._fold()` ne traite plus que les **2 000 premiers caractères** ; le texte arbitré est borné à 2 000 caractères avec log `stt_text_capped` ; étapes `hallucination_raw` et `hallucination_arb` ajoutées pour séparer les deux appels au filtre.
- **Validation** : 17 tests ciblés verts (dont texte de 80 000 caractères), ruff vert. Suite complète en cours. Aucune issue fermée.

### 49. Troisième blocage 06/12 (16:41) — étapes fines, coupe-circuit UIA, cache des fréquences (06/12 nuit)

- **Signalement** : dictée directe dans OpenCode sans problème ; ouverture de la fenêtre de correction et « Corriger ça » bloquent à nouveau (témoin transcription GPU, croix inactive). « Corriger le mot X » passe. Processus **5896/9704** tués.
- **Diagnostic** : avec `stt_stage`, le souffle bloqué s'arrête à **16:41:17 juste après `arbitrated`**, avant `alternatives` et avant le routage — donc **pas** dans `open_correction_for_last()` elle-même, mais dans le traitement post-arbitrage (vérification hallucination / rerank / chargement des fréquences / nettoyage des alternatives).
- **Correctifs** : étapes fines ajoutées (`hallucination_checked`, `scoring_loaded`, `reranked`, `processed`, `alternatives_ready`) et `transcription_stalled` journalise désormais `stage=_last_stage` — le prochain test dira exactement où ça s'arrête. Coupe-circuit `UIAReader.disabled` : après un premier `uia-timeout`, aucun nouveau thread COM n'est créé (le contexte vient alors du ShadowBuffer). `load_choice_frequencies()` met en cache le comptage du journal avec clé `(taille, mtime)` : une correction validée reste prise en compte, mais le fichier de 4,7 Mo n'est plus relu à chaque souffle.
- **Remarque utilisateur (pas un nouveau test)** : dans l'ancien test, la fenêtre de correction s'était ouverte mais le témoin restait sur « transcription GPU » ; il repassait en « en écoute » à la fermeture. Cause : ouverture par **clic HUD**, chemin qui ne remettait pas l'état (seul le chemin vocal le faisait). Correctif : `_restore_listening_state()` appelé à l'ouverture/fermeture de la correction et dans « Corriger X », en respectant micro coupé/veille.
- **Validation** : 37 tests ciblés verts (dont cache rafraîchi, coupe-circuit et état du témoin), ruff vert. Suite complète en cours. Aucune issue fermée.

### 48. Mémoire de contexte inter-souffles sans lecture d'écran (06/12 soir)

- **Demande** : l'utilisateur veut que l'application « se souvienne » qu'il y a un pluriel à accorder ou que le caractère précédent ne réclame pas d'espace — sans relire l'écran à chaque souffle (cause des deux blocages UIA).
- **Implémentation** : `postprocess/context_memory.py` — `ContextMemory.observe()` remplace un état compact (6 derniers mots, dernier caractère non blanc, indice de pluriel) à partir du texte injecté ou du texte UIA **quand il est déjà disponible** ; détection du pluriel par déterminant ou forme -s dont le singulier existe dans Lexique383 (déjà embarqué), aucun étiqueteur, aucun appel système. `prompt_hint()` ajoute un indice court à l'`initial_prompt` via `build_contextual_prompt(hint=...)` ; `preceding_char()` sert de repli à `adapt_typography_to_target` quand UIA est muette (parenthèse tapée à la main, virgule). La mémoire est aussi mise à jour après chaque correction validée (`_remember_context`).
- **Généralisation (demande suivante)** : ne pas se limiter à `-s` — `ContextMemory` croise Lexique383 et le dictionnaire MFA pour reconnaître **32 575 formes de pluriel** réelles, dont `-x` (`bijoux`), `-aux` (`chevaux`, `animaux`, `journaux`), `-eaux` (`eaux`). Genre déduit des déterminants (`la/une/cette` vs `le/un/ce`) puis de la famille d'accords. Nouveau module pur `postprocess/french_typography.py` (sources consultées 06/12 : guide OCDE, charte du Journal officiel, Imprimerie nationale via grammaire.org, Portail linguistique du Canada) : espace insécable avant `: ; ! ?`, `%`, `€`, guillemet fermant ; espace à l'intérieur des guillemets ; aucun espace autour de `@`, `/`, apostrophe, trait d'union ; ordinaux `1er/2e` soudés ; titres abrégés. `adapt_typography_to_target()` applique désormais ces règles à l'insertion, le reste reste un indice faible dans le prompt. Cache ~0,6 s une seule fois au démarrage ; aucun appel système.
- **Garde-fou** : tout est en RAM ; aucun nouveau appel UIA/WIN32 sur le chemin chaud. 37 tests ciblés verts (pluriels irréguliers, genre, casse, `@`, `%`, guillemets, ordinaux, contextes spéciaux, prompt), ruff vert ; **suite complète 300 passed, 0 failed**. À valider au terrain : les espaces insécables insérés automatiquement peuvent surprendre et doivent être confirmés par l'utilisateur.

### 47. Deuxième blocage 06/12 à l'ouverture de la correction — UIA borné par thread + watchdog (06/12 soir)

- **Signalement** : nouvelle tentative avec l'app, 16:06–16:07 ; journal arrêté à **16:07:45** juste après « Je tente deux », avant même le `command_recognized` de « corriger le mot deux ». Témoin bloqué sur transcription GPU, croix inactive. Processus **14780/23324** tués à la demande de l'utilisateur (qui repasse à Dragon en attendant).
- **Analyse** : l'ouverture de la correction appelle `target_reader.read(deep=True)` ; la descente UIA bornée à 60 nœuds/300 ms pouvait encore bloquer **dans un seul appel COM** sur Chromium. L'utilisateur rappelle que le contexte reste indispensable pour les accords automatiques : on ne le supprime pas, on le rend non bloquant.
- **Correctifs** : `UIAReader._bounded()` exécute chaque appel UIA dans un thread **daemon** avec COM initialisé dans le thread et délai maximal (0,4 s en dictée, 1 s en correction/recherche/remplacement) ; retour `None`/`[]`/`False` + diagnostic `uia-timeout` au lieu d'un gel. Le contexte des accords vient de la lecture UIA **quand elle répond**, sinon du ShadowBuffer (`prompt_ctx`) — comportement inchangé pour l'utilisateur. `open_correction_for_last()` journalise `target_text_read_miss` avec le diagnostic, sans jamais écrire le texte du document.
- **Diagnostic futur** : `main.py` journalise `stt_stage` (`segment_start`, `target_read`, `transcribed`, `arbitrated`, `alternatives`, `dispatch`) activable avec `PHENIX_TRACE_STAGES=0`. Watchdog Qt (`_check_transcription_watchdog`) : après 20 s sans nouvelle étape, log `transcription_stalled`, retour à « en écoute » et message — la croix reste utilisable.
- **Validation** : 57 tests ciblés verts, ruff vert ; **suite complète 291 passed, 0 failed** (le wrapper shell a rapporté un code 1 sans aucun échec dans la sortie pytest). À re-tester au terrain ; aucune issue fermée. L'issue #35 (watchdog) reste ouverte et l'issue #31 (lecture UIA) reste ouverte.

### 46. Bug bloquant 06/12 : transcription GPU figée, correctif UIA (06/12)

- **Signalement** : l'utilisateur a dicté son message avec l'app ; témoin bloqué sur « transcription GPU » dès la première parole, croix inactive, application sans réponse. Il a demandé de la tuer : processus `pythonw.exe` **12028/24312** (`-m phenix_voice.main --mute`) terminés de force.
- **Diagnostic** : `injection_trace.jsonl` s'arrête à **15:38:32** juste après `mic_state_changed` (muet → actif) ; aucun `target_read_miss`, aucune transcription, aucune exception → blocage **avant** `engine.transcribe()`, dans la lecture UIA ajoutée la veille. `UIAReader._control()` appelait `uiautomation.FindControl(root, …, maxDepth=6)` sur une fenêtre Chromium (OpenCode) : parcours d'arbre non borné, appels COM inter-threads et GIL/thread GUI bloqués.
- **Correctif** (`os_control/target_reader.py`) : `read(deep=False)` sur le chemin chaud (racine + patrons simples, **jamais** de descente ni de MSAA), `read(deep=True)` uniquement à l'ouverture de la correction et pour « Corriger X » ; descente remplacée par un BFS **borné à 60 contrôles / 300 ms** via `GetChildren()`, avec garde sur l'absence de `ControlType` dans les fakes. `services/correction.py:179` passe `deep=True`. Complément : l'appel à `_update_reader_target_from_foreground()` a été retiré du chemin chaud (le HWND n'est plus lié qu'à l'ouverture de la correction, et est remis à 0 à sa fermeture) pour ne jamais appeler `ControlFromHandle` sur Chromium pendant la dictée.
- **Prévention** : test `test_lecture_par_souffle_ne_parcours_pas_l_arbre_uia` — tout appel à `FindControl`/`GetChildren`/MSAA pendant la dictée échoue explicitement. 30 tests ciblés verts, puis **suite complète 287 passed, 0 failed** sur la version finale. À re-tester au terrain par l'utilisateur ; ne pas fermer d'issue avant son feu vert.

- **Issues ouvertes pour les contributeurs (demande du 06/12)** : #28 faux positif « etc » → « Effacer ça », #29 hallucinations Whisper, #30 moteur phonétique des commandes + panneau trié, #31 lecture UIA du texte tapé + repli, #32 clic unique sur [Appliquer], #33 refus grammaire persistant, #34 doc « souffles longs », #35 watchdog anti-blocage. #19 (Linux) et #22 (macOS) restent **ouvertes** et ont reçu un commentaire de repérage pour Mathieu et l'ami avec un Mac (couches abstraites, `docs/ARCHITECTURE.md` §3.4, tests `PHENIX_SKIP_HARDWARE=1`). Aucune issue fermée sans test terrain. **Correction d'affichage** : les corps et titres de #19/#22 avaient perdu leurs accents à la création (texte passé en ASCII) ; réécrits en UTF-8 (`gh issue edit`) et vérifiés — aucune occurrence de mojibake sur les issues #19 à #35.

### 45. Retour terrain 05/12 : refus de la grammaire, focus, rerank, UIA et homophones (05/12 soir)

- **Diagnostic journaux** (`injection_trace.jsonl`, 05/12) : 178 `suggestions_shown`/289 avec `chosen == raw_stt` (ex. 18:15:44 « OK, ce message… ») ; 10 `direct_rerank` dont `@gmail.com → @gemmail.com` (10:20:57), `est … bancale → et … bancal` (18:24:24), `Une remarque → UN remarque` (18:34:03) ; 37 `grammar_check` sur le texte **dicté** avec **0** `target_text_read` ; « Sous-titrage Radio-Canada » encore injecté à 00:26:37 ; 72 `correction_retry`.
- **Bouton « ✗ Refuser »** (`ui/hud.py`, `services/correction.py`) : chaque suggestion grammaticale a son bouton de refus, mémorisé dans `_rejected_grammar` (clé sans casse/accents) ; `_grammar_fixes()` filtre les refus et **limite l'application au dernier souffle** quand l'erreur y est (plus de phrase entière réécrite en majuscule) ; `_refresh_correction_after_apply()` ne rouvre que s'il reste un correctif accepté. Les suggestions purement casse (`Ok → OK`) sont écartées.
- **Une seule validation** : cliquer un choix ne rouvre plus le panneau (cause du double clic) ; le focus est rendu au document dans **toutes** les branches de remplacement (ShadowBuffer, UIA, souffle simple) et `_remember_correction_target()` ignore désormais les fenêtres Phénix (HUD/correction/épellation). Le [Appliquer la correction] unique suffit ; rien n'est inséré au clic sur le choix.
- **Rerank sécurisé** (`suggestion_scorer.py`) : marge 0,05 → **0,12**, refus des changements de mots-outils, d'adresses/URL, de chiffres et de casse initiale. `hallucination.py` rejette « Sous-titrage … Radio-Canada » avant injection et des alternatives ; les hypothèses identiques au texte source sont écartées.
- **Lecture du texte tapé** (`os_control/target_reader.py`) : descente UIA vers les contrôles `Edit`/`Document` (`FindControl`, profondeur 6), repli `LegacyIAccessible.Value` pour Scintilla, curseur déduit de la sélection et extrait des 400 caractères **avant** le curseur ; `target_hwnd` renseigné avant chaque transcription et trace `target_read_miss` (diagnostic sans texte).
- **Moteur d'homophones local** (`postprocess/homophones.py`) : index `prononciation → mots` construit depuis `corpus/french_mfa_ext.dict` (~105 000 mots, 0,37 s, cache), paires minimales `a/à`, `ou/où`, `son/sont`… ; variantes intégrées aux 9 hypothèses (badge **H**), et « Corriger le mot X » cherche désormais un homophone du texte dicté (`source=shadow-phonetic`) avec correspondance sur mots entiers (« son » ne trouve plus « sont » par sous-chaîne).
- **Validation** : suite complète de jalon **286 passed, 0 failed** (258 avant + 28 tests) ; `ruff check` 0 erreur et `ruff format --check` vert (17 fichiers de dérive de format préexistants reformatés au passage). Un bug de handler (`self` au lieu de `ctrl` dans `_handle_dictation`) a été corrigé avant le second commit. Rien n'est fermé : chaque point reste **à tester au terrain** par l'utilisateur, notamment le clic unique, le refus de grammaire et la lecture du texte tapé dans Notepad++/OpenCode.

### 44. Plausibilité branchée dans la dictée directe (05/12)

- `choose_best_text()` ne remplace le texte Whisper que si une alternative dépasse le score principal d'au moins **0,05**, et jamais quand le filet DTW a déjà tranché une commande vitale.
- Le lexique personnel, les fréquences de corrections validées, Grammalecte et le modèle bigramme sont chargés **une seule fois par souffle** et réutilisés pour le classement de la fenêtre de correction.
- Journal `direct_rerank` (avant/après) pour mesurer l'impact au terrain. 19 tests ciblés verts, ruff 0 erreur. À valider par l'utilisateur.

### 43. À tester au terrain + faux positif signalé (05/12)

- L'utilisateur confirme que « Corriger le mot X » semble fonctionner approximativement ; à affiner après son test complet (ne pas fermer d'issue avant).
- Faux positif à corriger plus tard : le mot **« etc »** et d'autres mots ont été reconnus comme la commande **« Effacer ça »**, ce qui efface le dernier souffle à tort. Piste : exiger une forme plus explicite ou vérifier la longueur/le contexte avant d'arbitrer en faveur de `SCRATCH_LAST`.
- Retour 05/12 00:36 : pas d'amélioration perceptible des suggestions ; grammaticaux ~90 % hors sujet ; segment de correction paramétrée parfois en majuscule. **« Sous-titrage Société Radio-Canada »** identifié dans les logs depuis le 14/11 (encore à 00:26) : ce n'est **pas** un reste de code de développement mais une **hallucination connue de Whisper** sur du bruit/non-parole (VAD trop permissif). Piste : rejeter les segments sans parole confirmée plutôt qu'une liste de phrases.
- Le modèle bigramme local devra aussi être exploité **au niveau de la dictée directe** (orienter les hypothèses Whisper, sans réécrire le texte sans validation).

### 42. Chantier cœur : score contextuel + modèle local qui s'affine (04/12 soir)

- `postprocess/suggestion_scorer.py` : score = 0,25 validité dictionnaire + 0,25 recouvrement avec le texte cible lu par UIA + 0,20 proximité avec le souffle + 0,10 fréquence des corrections validées + 0,20 modèle de langue local ; pénalité 0,12 sur les combinaisons.
- `postprocess/language_model.py` : bigrammes locaux dans `user_data/language_model.json`, initialisés depuis `corrections_log.jsonl` + `replace_last_inject`, puis **uniquement** mis à jour sur validation explicite (`_observe_validated`). Jamais entraîné sur le brut du STT (les fautes laissées dans le fichier de test ne deviennent pas la vérité).
- UI : grille 3×3 remplacée par une liste pleine largeur (retour « choix débordent »).
- 26 tests ciblés verts, ruff 0 erreur. À valider au terrain avant toute fermeture.

### 41. Homophonie « ça » / « chat » (04/12 soir)

- Logs 23:19:56 : le STT a entendu « corriger ça », pas « corriger chat ». Nouvelle forme explicite **« Corriger le mot X »** qui lève l'ambiguïté ; « Corriger ça » reste la correction du dernier souffle.
- Limite restante : le mot « chat » **tapé** dans le chat OpenCode n'est pas lisible par UIA (aucun `target_text_read`) ; le repli ne couvre que le texte dicté. À tester uniquement sur du texte dicté pour l'instant.
- 27 tests ciblés verts, ruff 0 erreur. Aucune issue fermée.

### 40. Réflexion sur la qualité des suggestions (04/12 soir)

- `docs/REFLEXION_SUGGESTIONS.md` : taxonomie des erreurs (homophones, flexion/accord, acoustique, jargon, ponctuation), générateurs par type, score unifié avec apprentissage **uniquement sur validation explicite**, métrique top-3, et refonte UI (liste pleine largeur au lieu de la grille 3×3).
- Aucun code modifié ; décision de priorité attendue de l'utilisateur. Ne pas fermer d'issue avant son test terrain.

### 39. Retour terrain 04/12 soir — « Corriger X » et grammaire (à re-tester)

- « Texte introuvable » : le lecteur UIA ne renvoie rien (aucun `target_text_read` dans les logs). Repli ajouté : chercher X dans le texte du ShadowBuffer (phrase en cours), retrouver les souffles chevauchés et réécrire la phrase sur validation.
- Correction grammaticale : les boutons sont désactivés tant que la saisie manuelle dans le champ n'est pas validée, pour ne plus écraser le dernier souffle corrigé.
- 48 tests ciblés verts, ruff 0 erreur. **Non fermé** : à valider au terrain avant de clore toute issue.

### 38. Correctifs terrain « Corriger X » et focus (04/12 soir)

- `focus_restore_failed` à 3 reprises alors que le focus était peut-être accordé : comparaison de `HWND` ctypes par **identité** → `_handle_value()` compare les valeurs numériques.
- `ShowWindow`/`BringWindowToTop` retirés de `focus_window()` : ils pouvaient réduire/réordonner l'application cible (retour utilisateur).
- « Corriger X » renvoyait « Texte introuvable » : le lecteur UIA lisait le contrôle **focalisé** (le HUD) au lieu du document. `UIAReader.target_hwnd` est renseigné depuis `_correction_target_hwnd` via `_bind_reader_target()`, avec `ControlFromHandle()` en priorité.
- 27 tests ciblés verts, ruff 0 erreur.

### 37. Dernières issues techniques fermées (04/12)

- **#10** : `dictation_debug.jsonl` supprimé ; `session_trace.jsonl` est l'unique source (latence et alternatives incluses).
- **#11** : `AsyncWriter` (file + thread dédié, handles réutilisés) pour `SessionTraceLogger` et `InjectionTraceLogger` ; purge WAV périodique (compteur en mémoire).
- **#12** : `profile_executor` mono-thread : snapshot `avant_correction` puis sauvegarde de la règle, ordre garanti sans gel du GUI ; fermeture propre des writers/executor dans `shutdown()`.
- Suite complète : **258 passed, 0 failed**, ruff 0 erreur. Issues ouvertes : 2 (portage uniquement).

### 36. Issues #20 et #21 fermées (04/12)

- **#20** : mode privé `PHENIX_PRIVATE=1` (erreurs seulement, ni texte ni WAV), purge `tools/purge_logs.py`, README : contenu des journaux et procédure.
- **#21** : `tools/bench_hw.py` produit `logs/bench_hw.json` + `.md` (médiane 346,8 ms, p90 347,1 ms sur 4 segments), tableau de configurations honnête (« non vérifié » partout sauf la machine testée).
- Suite complète de jalon : **254 passed, 0 failed**, ruff 0 erreur. Issues ouvertes : 5.

### 35. Issues #14 et #15 fermées (04/12)

- **#14** : DTW vectorisé par anti-diagonales avec choix automatique du chemin (double boucle sous 6000 cellules, vectorisé au-delà) ; identité stricte des distances vérifiée ; `tools/bench_dtw.py` mesure le gain (x1,7 sur 120x125).
- **#15** : 5 tests sans matériel pour `capture`, `injector`, `snapshot` (création + restauration), `onnx_dynamic_encoder`.
- Suite complète de jalon : **251 passed, 0 failed**, ruff 0 erreur. Issues ouvertes : 7.

### 34. Issues #4 et #16 fermées, suite complète 245 verts (04/12)

- **#4** : commande « Restaurer <nom> » / « Restaurer le profil » dans le registre ; `restore_profile_snapshot()` utilise `list_snapshots`/`restore_snapshot`, journalise `profile_restored` — validation vocale explicite.
- **#16** : tous les `except Exception: pass` silencieux remplacés par des exceptions typées avec commentaire ou journalisation (`cleanup_failed`, `dictation_log_failed`).
- Suite complète de jalon : **245 passed, 0 failed**, ruff 0 erreur. Issues ouvertes : 9.

### 33. Fermeture des issues #6 et #7 (04/12)

- **#6** : `encoder_ms`/`decoder_ms`/`beam_ms`/`bucket`/`provider` désormais journalisés dans `dictation_debug.jsonl` ; champ mort `ProcessedUtterance.raw_text` et ses 24 écritures supprimés ; paquet `storage/` fantôme supprimé.
- **#7** : une seule implémentation `normalize_key()` avec option `strip_accents` ; `plausibility._normalize` et `calibration_studio._normalize_for_match` délèguent.
- 39 tests ciblés verts, ruff 0 erreur. Issues ouvertes : 11.

### 32. Fermeture des issues #17, #8, #9 (04/12)

- **#9** : duplication de la capture de fenêtre cible remplacée par `_remember_correction_target()` ; la table `intent → handler` de #18 couvre le boilerplate de fin-de-commande.
- **#8** : `set_sleep_state()` centralise état/HUD/journal des transitions veille/écoute ; `toggle_sleep`, `_handle_sleep` et `_handle_wake` l'appellent.
- **#17** : `ARCHITECTURE.md` et `README.md` corrigés (plus de promesse SQLite ; stockage JSON réel ; restauration des snapshots annoncée comme non exposée, issue #4). `uiautomation` est désormais utilisé via `TargetReader`.
- 20 tests ciblés verts, ruff 0 erreur. Issues ouvertes : 13 (hors portage).

### 31. Fermeture d'issues déjà traitées (04/12)

- **#1** chaîne qualité : CI GitHub Actions, ruff, templates PR/ISSUE en place depuis `ab6355a` + `722d694`.
- **#23** qualité des suggestions : sous-tâches (a)-(f) livrées ; bench décide de garder le beam désactivé par défaut (`logs\bench_suggestions.json`).
- **#3** classe morte `DirectTextInjector` supprimée de `os_control/injector.py` (imports morts retirés).
- 18 tests ciblés verts, ruff 0 erreur. Issues ouvertes : 16.

### 30. Bench terrain du beam search (04/12)

- 8 cas extraits de `session_trace.jsonl` et joués avec `tools/bench_suggestions.py --beam` : rapport `logs\bench_suggestions.json`.
- Résultat : beam améliore le top-3 dans **2 cas sur 8**, ne le dégrade jamais, mais ajoute 26 à 245 ms. En corrigeant `total_ms` pour inclure le beam (`32d990c`), latence médiane passe de ~354 ms (glouton) à ~518 ms (beam) — au-delà de la cible 400 ms.
- **Décision** : ne pas activer `PHENIX_BEAM=1` par défaut. Le beam reste activé **à la demande** pendant une correction (déjà en place pour le redit, issue #24).

### 29. Issues bug #13 et #5 fermées (04/12)

- **#13** : `ShadowBuffer` protégé par un `RLock` sur 11 méthodes partagées (injections, corrections, lecture du contexte) ; test de 60 injections concurrentes sans perte.
- **#5** : `learn_word_mapping()` appelé depuis « + Forme orale » et arbitre rechargé — les règles mot-à-mot ne sont plus figées.
- Banc : `tools/prepare_bench_cases.py` extrait 8 cas récents (WAV + texte accepté) depuis `session_trace.jsonl`.

### 28. Suite complète de jalon et nettoyage du prompt de reprise (04/12)

- Suite complète : **240 passed, 0 failed** ; ruff 0 erreur. Issues #23 à #27 livrées ; #23 reste ouverte pour le bench terrain décidant du beam par défaut.
- `PROMPT_REPRISE.md` réécrit : section 4 = **état actuel + prochaines étapes + pièges uniquement** ; entrées « FAIT » supprimées (historique dans ce journal). Sections 1-3 = contexte stable.

## Session 1 — 10 Novembre 2026 : Cadrage, Cahier des Charges, Architecture & Initialisation

### 1. Objectif de la session
Débroussailler le projet à partir de zéro avec l'utilisateur, recueillir ses besoins précis liés à son usage quotidien de *Dragon NaturallySpeaking* et à sa situation de handicap moteur avec diction légèrement dysarthrique, concevoir une architecture technique locale adaptée à son matériel, planifier le développement et initialiser le dépôt GitHub.

### 2. Recueil des besoins & Décisions fonctionnelles clés
- **Profil utilisateur** :
  - Utilisateur expert de *Dragon NaturallySpeaking Professional Individual*, handicapé moteur avec une diction légèrement dysarthrique.
  - Utilise un périphérique de pointage/clic de manière fluide (ce qui permet des interfaces hybrides Voix + Souris très efficaces).
  - Possède des compétences en développement logiciel et développe par l'intermédiaire d'agents IA.
- **Points de douleur majeurs identifiés sur Dragon et solutions retenues** :
  1. **Suppression totale de la « Boîte de dictée »** : Obligation d'écrire directement dans 100 % des fenêtres (y compris Electron, OpenCode, navigateurs, terminaux) via un *Shadow Buffer* (tampon mémoire synchronisé) combiné à `SendInput` et `Windows UI Automation`.
  2. **Protection des commandes de correction elles-mêmes** : Si la reconnaissance dérive et que l'utilisateur ne peut plus dire *« Corriger ça »*, il est bloqué. Les commandes de correction doivent donc être personnalisables ET reconnaissables par **empreinte acoustique directe** (indépendamment de la transcription textuelle).
  3. **Lutte contre la dérive du profil vocal (*Profile Drift*)** : Lors d'une correction, il faut pouvoir distinguer deux cas :
     - *Erreur du logiciel* (prononciation habituelle mal reconnue) $\rightarrow$ **Corriger & Apprendre**.
     - *Bafouillage / Toux / Fourche de l'utilisateur* $\rightarrow$ **Corriger SANS apprendre** (commande dédiée type *« Oups / J'ai fourché »* qui corrige le texte mais jette l'audio pour ne jamais polluer le profil), complété par des **Snapshots** (points de restauration) du profil.
  4. **Apprentissage souple de la dysarthrie** :
     - Studio d'étalonnage initial et continu (phonèmes, syllabes, mots, phrases) avec question de validation : *« Avez-vous prononcé normalement sans erreur ? »*.
     - Dictionnaire déterministe prioritaire : *« Si tu entends A, écris toujours B »*.
     - Support de profils selon la fatigue vocale (pour l'utilisateur ou pour l'ouverture du logiciel à d'autres personnes handicapées).
  5. **Modernisation de l'apprentissage du vocabulaire** : Remplacement du connecteur mail obsolète de Dragon par un importateur moderne de documents et d'e-mails envoyés (`.mbox`, `.eml`, IMAP/OAuth, collage) + adaptation au contexte de l'application active.
  6. **Contrôle complet de Windows** : Clics souris vocaux, déplacement souris vocal (*MouseGrid* / UI Automation), gestion des fenêtres et macros vocales, dans l'optique d'un logiciel ouvert et accessible à tous sur des machines moyennes.

### 3. Audit matériel & Décisions architecturales
- **Matériel inspecté sur le PC de développement** :
  - **CPU** : AMD Ryzen 7 3700X (8 cœurs / 16 threads)
  - **RAM** : 16 Go
  - **GPU** : **AMD Radeon RX 5700 XT (8 Go VRAM)**
- **Conséquence architecturale critique** :
  - Pas de GPU NVIDIA $\rightarrow$ Interdiction d'utiliser des bibliothèques dépendant exclusivement de CUDA.
  - Choix d'une stack multi-GPU **Vulkan / DirectML / ONNX** (`whisper.cpp` avec backend Vulkan ou `onnxruntime-directml` pour l'inférence < 400 ms, et `torch-directml` + `PEFT/LoRA` pour le ré-entraînement local sur carte AMD Radeon).

### 4. Nommage et livrables créés lors de cette session
- **Nom choisi pour le projet** : **Phénix Voice** (dépôt GitHub privé : `phenix-voice` sur le compte `HandigamerFR`).
- **Fichiers créés** :
  - `README.md` : Présentation générale et navigation dans la documentation.
  - `docs/CAHIER_DES_CHARGES.md` : Spécifications fonctionnelles complètes (5 modules).
  - `docs/ARCHITECTURE.md` : Architecture technique en 4 étages, stack AMD Vulkan/DirectML, arborescence cible et feuille de route en 6 phases.
  - `JOURNAL_DE_BORD.md` : Ce journal de développement.
  - `PROMPT_REPRISE.md` : Prompt de reprise synthétique prêt à l'emploi pour initialiser les futures sessions IA.
  - `AGENTS.md` : Fichier lu automatiquement par OpenCode pour charger le contexte dès l'ouverture du dossier.
  - `.gitignore` : Exclusion des modèles lourds, environnements virtuels et données vocales privées.

### 5. Prochaine étape prévue (Session 2)
Démarrer la **Phase 1 (Socle Audio, Accélération GPU AMD & Dictée Universelle de base)** :
1. Mettre en place l'environnement Python (`pyproject.toml` / `.venv`).
2. Tester et valider le moteur de transcription local accéléré par la carte **AMD Radeon RX 5700 XT** (mesurer la vitesse de transcription en millisecondes en français).
3. Implémenter la capture microphone avec détection de souffle (*Silero VAD*) et une première dictée directe universelle (`SendInput`) sans boîte de dictée.

---

## Session 2 — 10 Novembre 2026 : Réalisation et Validation de la Phase 1 (Socle Audio, GPU AMD DirectML < 250 ms & Dictée Universelle)

### 1. Objectif de la session
Construire et valider l'intégralité de la **Phase 1** : initialisation du projet Python, mise au point et optimisation du moteur de transcription local *Whisper Large-v3-Turbo (FP16)* sur la carte graphique **AMD Radeon RX 5700 XT** pour passer sous la barre des `< 400 ms` de latence, découpage par souffle (*Silero VAD*), ponctuation hybride, injection clavier universelle (`SendInput`) et barre flottante *No-Focus* PySide6.

### 2. Travaux réalisés & Optimisations techniques majeures sur le GPU AMD Radeon RX 5700 XT
1. **Environnement Python (`pyproject.toml` & `.venv` sous Python 3.11 64-bit via `uv`)** :
   - Installation de `onnxruntime-directml` (`DmlExecutionProvider` actif sur la Radeon RX 5700 XT), `sounddevice` (microphone détecté : `Microphone (K66)`), `PySide6`, `pynput`, `uiautomation`, `tokenizers`, `onnx`.
   - Correction de l'encodage du fichier `.pth` editable dans `.venv` pour supporter les chemins Windows contenant des caractères accentués (`reconnaissance vocale adaptée`).
2. **Optimisation majeure du moteur GPU AMD (`src/phenix_voice/stt/engine.py` & `mel.py`)** :
   - Modèle retenu : **Whisper Large-v3-Turbo en FP16** (`onnx-community/whisper-large-v3-turbo`, encodeur 32 couches + décodeur 4 couches).
   - **Problème identifié lors du benchmark initial** : Le graphe ONNX standard de l'encodeur Whisper fige la fenêtre d'entrée à **30 secondes fixes (`3000` trames / `1500` tokens)** et copie le cache KV entre CPU et GPU à chaque token décodé, donnant une latence initiale de `~1479 ms`.
   - **Triple optimisation mise en place** :
     1. **Patch dynamique du graphe ONNX de l'encodeur (`build_or_get_dynamic_encoder`)** : Remplacement automatique des cibles `Reshape` figées `[-1, 1500, ...]` par `[0, -1, ...]` dans les 32 couches d'attention et découpage dynamique (`Slice`) de `embed_positions.weight` à la longueur réelle du palier.
     2. **Palier fixe rapide pré-chauffé (`600` trames = 6,0 secondes)** : DirectML conserve en cache le plan d'exécution DirectX12 compilé tant que la forme d'entrée reste constante. Comme 98 % des souffles de dictée durent moins de 5,4 secondes, fixer le palier rapide à `600` trames élimine toute recompilation de shaders entre les phrases.
     3. **Zero-Copy GPU IOBinding (`dml`, device 0)** : Les états cachés de l'encodeur (`last_hidden_state`) et tout le cache KV (`past_key_values` encodeur et décodeur) restent à 100 % dans la VRAM de la Radeon RX 5700 XT d'un bout à l'autre du décodage.
   - **Résultat du benchmark sur l'AMD Radeon RX 5700 XT** :
     - Commande / souffle court (`1,75 s`, ex. *« Corriger ça. »*) : **197 ms** de bout en bout.
     - Phrase complète (`4,30 s`, ex. *« Bonjour, je dicte directement dans la fenêtre active. »*) : **251 ms** de bout en bout (soit un gain de **6x** par rapport aux `1479 ms` initiaux, largement sous la cible `< 400 ms`).
   - Extraction simultanée des **alternatives proches** (`TranscriptionResult.alternatives`) dès le décodage pour préparer la barre de correction de la Phase 2.
3. **Capture Microphone & Découpage par souffle (`src/phenix_voice/audio/vad.py` & `capture.py`)** :
   - Intégration de **Silero VAD v5 ONNX** (`< 0,2 ms` par bloc de 32 ms) et du découpeur `BreathSegmenter` avec pré-tampon de `288 ms` (pour ne jamais couper la première consonne) et détection de micro-pause à `384 ms`.
4. **Post-Processeur de Ponctuation Hybride & Routeur (`src/phenix_voice/postprocess/punctuation.py`)** :
   - Prise en charge de la ponctuation parlée française (*« point »*, *« virgule »*, *« point à la ligne »*, *« nouveau paragraphe »*, *« point d'interrogation »*, *« point d'exclamation »*, *« deux-points »*, *« ouvrir/fermer les guillemets »*...) combinée à la ponctuation automatique de Whisper et à la gestion de l'espacement inter-souffles.
   - Commandes vocales système de base : *« Au repos »* (mise en veille), *« Écoute »* (sortie de veille), *« Oups / Effacer ça / Rayez ça »* (effacement immédiat du dernier souffle).
5. **Injection Directe Universelle & Barre Flottante No-Focus (`src/phenix_voice/os_control/` & `ui/hud.py`)** :
   - `DirectTextInjector` : Injection clavier Unicode directe via `Win32 SendInput` par lots + pile d'annulation du dernier souffle (`VK_BACK`).
   - `PhenixHUD` : Barre flottante PySide6 avec style étendu Win32 `WS_EX_NOACTIVATE | WS_EX_TOPMOST` permettant de cliquer à la souris sur *[Pause / Actif (F8)]* ou *[⌫ Effacer souffle (« Oups »)]* **sans jamais voler le focus clavier de la fenêtre cible**.
6. **Tests automatisés (`tests/test_phase1.py`)** :
   - 4 suites de tests unitaires, d'intégration GPU et de validation sur la vraie voix de l'utilisateur passées avec succès (`4 passed`).
7. **Mini-Studio d'Étalonnage & Diagnostic sur la vraie voix de l'utilisateur (`src/phenix_voice/ui/calibration_studio.py` & `audio/fingerprints.py`)** :
   - Suite au premier essai en direct où le moteur reconnaissait très peu de phrases, création d'un **Mini-Studio d'Étalonnage PySide6** pilotable 100 % à la souris (avec VU-mètre et question anti-pollution *« Avez-vous prononcé cet élément avec votre diction habituelle ? »*).
   - Enregistrement de 6 échantillons de référence par l'utilisateur (`Écoute`, `Au repos`, `Corriger ça`, `Oups`, et 2 phrases avec ponctuation dictée) sur son micro **`Microphone (K66)`**.
   - **Découvertes scientifiques majeures issues de l'analyse des 6 fichiers `.wav` réels** :
     1. Le palier trop court de `600` trames (6 s) dégradait le puits d'attention (*attention sink*) de Whisper sur la voix réelle en environnement réel (`"Écoute"` devenait `"D'accord."`, `"Au repos"` devenait `"Je suis hyper."`, `"Oups"` devenait `"Unch"`). Le passage au palier fixe **`1200` trames (12 s)** + **normalisation automatique de gain (AGC à `0.85`)** + **prompt lexical calibré** a restauré **100 % de reconnaissance exacte sur les 6 enregistrements en 435 à 700 ms**.
     2. Allongement du délai de micro-pause VAD de `384 ms` à **`640 ms`** (et durée max de segment à `10,5 s`) pour respecter le rythme d'articulation dysarthrique sans hacher les phrases.
     3. Identification des premières équivalences phonétiques propres à la diction de l'utilisateur (ex. *"point à la ligne"* entendu comme *"pour la ligne"* / *"pour un aligné"*, *"point d'interrogation"* entendu comme *"pour l'interrogation"*).
     4. Mise en place dès maintenant du module **`AcousticCommandProtector` (`src/phenix_voice/audio/fingerprints.py`)** par empreintes acoustiques Log-Mel + DTW cosinus sur les 4 commandes vitales enregistrées.

### 3. Prochaine étape prévue (Phase 2)
Démarrer la **Phase 2 (Shadow Buffer, Sélection Vocale sur place & Interface de Correction Anti-Dérive)**.

---

## Session 3 — 10 Novembre 2026 : Studio d'Étalonnage Étendu (12 Commandes), Arbitre de Plausibilité Contextuelle, Mode 100 % Hors-Ligne & Phase 2 Complète

### 1. Objectif de la session
1. Éviter tout conflit de commandes de veille/réveil avec *Dragon NaturallySpeaking* pendant la période de cohabitation, et ajouter une vraie coupure totale du micro (commandes vocales dédiées + touche physique `F8`).
2. Étendre le **Studio d'Étalonnage** aux 12 commandes quotidiennes de l'utilisateur et analyser ses nouveaux enregistrements.
3. Remplacer le dictionnaire aveugle `A -> B` par un **Arbitre de Plausibilité Contextuelle & Acoustique (`PlausibilityArbitrator`)** qui évalue si ce que le modèle entend a du sens dans le contexte (ex. préserver *« La loi a été adoptée »* tout en corrigeant *« reconnaissance vocale adoptée pour un aligné »*).
4. Verrouiller le fonctionnement **100 % hors-ligne (`local_files_only=True`)** pour qu'aucune requête réseau (même de vérification de cache HuggingFace au démarrage) ne soit jamais émise.
5. Livrer la **Phase 2 complète** : *Shadow Buffer*, commandes *« Corriger ça »*, *« Choisir un / deux / trois »*, *« Sélectionner [mot] »*, *« Presser Entrée »*, et volet de correction *No-Focus* séparant **« 🧠 Corriger & Apprendre »** de **« 🛡️ Corriger SANS apprendre (Oups) »**.

### 2. Travaux réalisés & Résultats
1. **Étalonnage vocal étendu sur 12 commandes (`src/phenix_voice/ui/calibration_studio.py`)** :
   - Enregistrement et validation par l'utilisateur de : `Phénix écoute`, `Phénix repos`, `Couper Phénix`, `Effacer ça`, `Presser Entrée`, `Corriger ça`, `Oups`, `Choisir un`, `Choisir deux`, `Point à la ligne`, `Nouveau paragraphe`, `Point d'interrogation`.
   - Extraction automatique des confusions phonétiques propres à sa diction dans `user_data/learned_rules.json` (ex. `"phoenix hoppo" -> "Phénix repos"`, `"choisir de" -> "Choisir deux"`, `"pressez entrée" -> "Presser Entrée"`).
2. **Arbitre de Plausibilité Contextuelle & Acoustique (`src/phenix_voice/postprocess/plausibility.py`)** :
   - Désactivation par défaut du remplacement aveugle à 100 % sur le texte libre (conservé uniquement en option `--strict-dict` pour d'autres profils).
   - Combinaison de 3 signaux : certitude acoustique de Whisper (`confidence` + `alternatives`), score de plausibilité linguistique française (pénalisation des bégaiements de décodage et pseudo-mots), et contexte sémantique de la phrase (préférences contextuelles `adoptée` vs `adaptée`).
   - Les confusions de commandes ne sont déclenchées que sur des énoncés courts isolés (`<= 2,7 s`).
3. **Verrouillage 100 % Hors-Ligne (`src/phenix_voice/stt/engine.py`)** :
   - Ajout de `_resolve_local_or_download(..., local_files_only=True)` : zéro requête réseau pendant la parole ET zéro ping HuggingFace au démarrage dès que le modèle est en cache local.
4. **Phase 2 : Shadow Buffer, Contrôle Micro 3 États & Barre de Correction Anti-Dérive (`shadow_buffer.py`, `hud.py`, `main.py`)** :
   - **3 états de micro** :
     - `🟢 ÉCOUTE ACTIVE`
     - `🟠 VEILLE (« Phénix repos » / F9)` : réveil par *« Phénix écoute »* (aucun conflit avec *« Au repos / Écoute »* de Dragon).
     - `🔴 MICRO COUPÉ (OFF / F8)` : déclenchable à la voix par *« Couper Phénix »* ou par la touche physique **`F8`** / clic souris. Coupe totalement le flux audio (ne se réveille jamais tout seul à la voix).
   - **Shadow Buffer (`src/phenix_voice/os_control/shadow_buffer.py`)** :
     - Conserve les derniers segments injectés avec leur texte, nombre exact de `VK_BACK`, alternatives et audio PCM en RAM.
     - Supporte le remplacement sur place (`replace_last`), la sélection de mot par déplacements curseur (`select_word_in_last_segments` via `Shift + Left`) et la touche `Entrée` (`press_enter_key`).
   - **Volet de Correction Anti-Dérive dans le HUD No-Focus (`src/phenix_voice/ui/hud.py`)** :
     - Affiche les alternatives numérotées `1, 2, 3` cliquables à la souris (sans perte de focus clavier) ou activables à la voix (*« Choisir un / deux / trois »*), ou remplacement direct en re-dictant la phrase.
     - Bouton/commande de bascule **« 🧠 Mode : Corriger & Apprendre »** (sauvegarde le couple `(WAV, Texte corrigé)` dans `user_data/corrections_learned/` pour le futur Fine-Tuning LoRA) vs **« 🛡️ Mode : SANS Apprendre (Oups, j'ai fourché) »** (détruit l'audio en RAM).
5. **Validation automatisée (`tests/test_phase1.py` & `tests/test_phase2.py`)** :
   - **7 tests sur 7 passés (`7 passed`)**, incluant la validation à **100 % sur les 12 enregistrements vocaux réels de l'utilisateur**.

### 3. Prochaine étape prévue (Phase 3 & Phase 4)
1. Tester en direct la barre Phase 2 enrichie (avec démarrage `--mute` activable par `F8`).
2. **Phase 3 & 4** : Gestionnaire de vocabulaire personnel + importateur moderne de documents/e-mails + Pipeline de consolidation **Fine-Tuning LoRA local (DirectML)** sur les échantillons du Studio et des corrections validées + Gestionnaire de **Snapshots (Points de restauration)** du profil vocal.

---

## Session 4 — 10 Novembre 2026 : Aide Vocale Contextuelle, Correction Manuelle & Démarrage 100 % Hors-Ligne

### 1. Objectif de la session
Répondre à trois besoins prioritaires identifiés en test direct : (1) savoir quelles commandes vocales sont disponibles à tout moment, (2) pouvoir corriger manuellement (au clavier/souris) un segment et préparer la correction de parties de libellé, (3) garantir qu'aucune requête réseau n'est émise au démarrage.

### 2. Travaux réalisés
1. **Panneau « Que puis-je dire ? » (`src/phenix_voice/ui/hud.py`, `main.py`, `postprocess/punctuation.py`)** :
   - Nouveau bouton **`[❓ Que puis-je dire ?]`** et commande vocale **« Que puis-je dire ? »** (avec variantes) affichant/masquant une aide contextuelle selon l'état : **Micro coupé**, **Veille**, **Écoute active** ou **Volet de correction ouvert**.
   - Rappel explicite des commandes critiques (ex. **« Couper Phénix » / « Éteindre Phénix »**, **`F8` / `F9`**, **« Phénix écoute/repos »**, **« Corriger ça »**, **« Choisir un/deux/trois »**, **« Oups »**, **« Presser Entrée »**, ponctuation dictée).
2. **Correction manuelle dans le volet de correction (`src/phenix_voice/ui/hud.py`, `main.py`)** :
   - Ajout d'un champ texte éditable pré-rempli avec le segment à corriger + bouton **`[✅ Appliquer la correction]`** (activation temporaire du focus Win32 uniquement lors de l'édition manuelle pour ne pas voler le focus en dictée normale).
   - Conservation de la re-dictée complète pendant correction ouverte et des alternatives 1/2/3, avec choix **« Corriger & Apprendre » / « SANS apprendre »**.
3. **Démarrage 100 % hors-ligne (`src/phenix_voice/stt/engine.py`)** :
   - Chargement des fichiers Whisper via cache local en priorité (`local_files_only=True` quand disponible) pour éviter toute requête réseau au démarrage (zéro octet réseau pendant la dictée, et plus de ping de vérification HuggingFace au lancement si le modèle est présent).
4. **Cahier des charges (`docs/CAHIER_DES_CHARGES.md`)** :
   - Ajout explicite de la future **correction/sélection sur textes longs** via *UI Automation (TextPattern/ValuePattern)* + historique multi-segments du *Shadow Buffer* (occurrences multiples à la Dragon), et politique de **mise à jour de modèle uniquement manuelle avec avertissement et sauvegarde anti-casse**.

### 3. Prochaine étape prévue (Phase 3 & 4)
1. Tester en direct l'aide « Que puis-je dire ? » et la correction manuelle dans le volet de correction.
2. **Correction sur texte long (priorité fonctionnelle)** : étendre le *Shadow Buffer* à l'historique multi-segments et intégrer *UI Automation* pour sélectionner/corriger n'importe quel mot/expression dans un texte long (gestion des occurrences).
3. **Phénix Studio & Apprentissage** : vocabulaire personnel, importateur documents/e-mails, snapshots de profil, et pipeline **Fine-Tuning LoRA local (DirectML)** sur échantillons validés.


---

## Session 5 — 10 Novembre 2026 : Correctif Critique Anti-Auto-Apprentissage du Volet de Correction

### 1. Problème identifié
Lorsqu'une correction était ouverte, toute nouvelle dictée était appliquée automatiquement comme remplacement du segment (et potentiellement enregistrée en « Corriger & Apprendre »), ce qui a provoqué l'enregistrement de 5 échantillons de correction erronés dans `user_data/corrections_learned/` (sessions courtes, aucun fine-tuning LoRA exécuté).

### 2. Correctifs appliqués
1. **Fin de l'application automatique** (`src/phenix_voice/main.py`, `src/phenix_voice/ui/hud.py`, `src/phenix_voice/postprocess/punctuation.py`) :
   - Une dictée prononcée pendant que le volet de correction est ouvert est désormais proposée dans le champ de correction **sans être appliquée**.
   - Ajout de la commande/intention **`APPLY_CORRECTION`** (« Valider la correction », « Appliquer la correction », « C'est corrigé », etc.) et validation explicite obligatoire (bouton **[Appliquer la correction]**, choix 1/2/3, ou commande vocale de validation).
   - Aide contextuelle mise à jour pour refléter ce comportement sécurisé.
2. **Retour arrière sur les mauvaises corrections apprises** :
   - Les 5 couples WAV/log enregistrés à tort ont été mis en quarantaine dans `user_data/corrections_quarantine/<horodatage>/` et `user_data/corrections_learned/corrections_log.jsonl` a été réinitialisé (le modèle acoustique n'a pas été ré-entraîné ; seules les données de futur apprentissage ont été nettoyées).

### 3. Prochaine étape prévue
1. Re-tester le flux de correction sécurisé en direct.
2. Poursuivre la correction sur texte long et Phénix Studio / pipeline LoRA (avec mécanismes de snapshots et réversibilité renforcés).


---

## Session 6 — 10 Novembre 2026 : Ponctuation non forcée, Mode Épellation NATO et commande « Annuler sans apprendre »

### 1. Objectif de la session
Appliquer avant test utilisateur trois correctifs/évolutions prioritaires du système de correction : (1) éviter la ponctuation automatique qui casse les phrases inachevées, (2) permettre l’épellation via l’alphabet radio international (NATO) pour faciliter les corrections, (3) remplacer la commande « Oups » (trop courte et facilement confondue) par une commande plus robuste.

### 2. Travaux réalisés
1. **Ponctuation automatique assouplie (`src/phenix_voice/postprocess/punctuation.py`)** :
   - La ponctuation finale auto-ajoutée par Whisper (**point/virgule**) est désormais retirée lorsque la ponctuation n’a pas été dictée explicitement, afin de ne plus forcer une syntaxe incorrecte sur un groupe de mots ou une phrase inachevée.
   - Les commandes de ponctuation/mise en forme dictées explicitement sont conservées (ex. « point à la ligne », « nouveau paragraphe », « point d’interrogation », « virgule », « points de suspension », etc.).
   - Ajustement de la logique de capitalisation de début de phrase après ponctuation de fin explicite.
2. **Mode épellation alphabet radio NATO (`src/phenix_voice/postprocess/punctuation.py`, `src/phenix_voice/main.py`, `src/phenix_voice/ui/hud.py`)** :
   - Nouvelles intentions/commandes : **« Mode épellation »** (entrée) et **« Fin épellation » / « Mode dictée »** (sortie).
   - En mode épellation, les énoncés sont convertis via l’alphabet radio (Alpha, Bravo, Charlie, Delta, Echo, Foxtrot, Golf, Hotel, India, Juliett, Kilo, Lima, Mike, November, Oscar, Papa, Quebec, Romeo, Sierra, Tango, Uniform, Victor, Whiskey, X-ray, Yankee, Zulu, + variantes FR/EN courantes, « espace », lettres/chiffres isolés) et injectés comme lettres, sans mise en forme de dictée classique.
   - Fonctionne aussi pendant une correction ouverte : la proposition épelée est placée dans le champ de correction **sans application automatique** (validation explicite requise). Les commandes de contrôle/sortie restent gérées pour éviter la confusion avec des mots dictés.
3. **Remplacement de la commande « Oups » (`punctuation.py`, `main.py`, `hud.py`, `stt/engine.py`, données/tests`)** :
   - Commande principale remplacée par **« Annuler sans apprendre »** (formes reconnues : « Annuler sans apprendre », « Ne pas apprendre », « Ne retiens pas », « Sans apprendre », « Corriger sans apprendre », « J’ai fourché », « J’ai bafouillé »). Le mot court « Oups » n’est plus une commande active.
   - Mise à jour de l’interface et des messages (« Sans apprendre / Effacer », aide contextuelle, états de correction), du prompt calibré STT, des règles apprises et du manifeste de calibration (`cmd_oups` mappé vers « Annuler sans apprendre ») pour cohérence.
4. **Tests** : mise à jour de `tests/test_phase1.py` et `tests/test_phase2.py` (nouvelle commande, vérification de non-forçage du point final auto, et conversion NATO de base). Exécution ciblée : `pytest -q tests/test_phase1.py tests/test_phase2.py -k "not amd_gpu_transcription and not user_voice_calibration and not calibrated_12_commands"` → **4 passed, 3 deselected**.

### 3. Prochaine étape prévue
1. Test utilisateur en direct des trois changements (ponctuation, épellation NATO en dictée/correction, « Annuler sans apprendre ») et ajustements éventuels de robustesse phonétique.
2. Poursuivre la correction/sélection sur textes longs (historique multi-segments + UI Automation) puis Phénix Studio / pipeline LoRA avec snapshots.


---

## Session 7 — 11 Novembre 2026 : Traçage d'injection, racine de la corruption (Bloc-notes Win11) & correctif à double chemin

### 1. Outils de diagnostic (commits `b184dfb`, `5844e19`, `1b07554`)
1. **Traçage étendu** : `logs/session_trace.jsonl` + **`logs/injection_trace.jsonl`** (`InjectionTraceLogger`) journalisent désormais, avec `session_id`, horodaté mono-fenêtre et fenêtre cible : démar/fin de session, `engine_ready`, pipeline audio, état micro/sommeil (avec `source` hotkey/ui/voice), contexte curseur, commandes reconnues/exécutées, injections/remplacements/sélections (`events_requested/inserted`, `send_ok`, `batch_results`, dernier caractère), et **exceptions** (`where`, `error`, `traceback`).
2. **Crash de démarrage corrigé** : ordre d'initialisation (`injection_logger`/`_session_id`/`trace_logger`/`snapshot_manager` avant `ShadowBuffer(action_logger=…)`).

### 2. Racine de la corruption d'injection (régression « dernier caractère répété »)
- **Symptôme** : longueur du texte toujours préservée, mais la queue est remplacée par la répétition du dernier caractère du lot (` ,`→`,,`, ` ont été`→`éééééééé`), plus des pertes ponctuelles.
- **Écarter notre code** : contenu du tableau `SendInput` vérifié octet par octet (bon `wScan`, bons `dwFlags`) → **notre envoi est correct**.
- **Banc d'essai** (`tools/injection_bench.py`) : injecte via le **code PRODUCTION** puis **relit** le texte reçu (presse-papier vidé avant chaque `Ctrl+A/Ctrl+C`), mêmes séquences sur **9 cibles** :
  | Cible | Résultat (chemin production) |
  |---|---|
  | Widget tkinter | 24/24 |
  | Contrôle d'édition Win32 natif | 36/36 |
  | Notepad++ | 36/36 |
  | LibreOffice Writer | conforme (seule l'autocorrection `'`→`’`/majuscule agit) |
  | Microsoft Word | conforme (idem autocorrection) |
  | Edge / Brave / Chrome | 18/18 chacun |
  | **Bloc-notes Windows 11** | **~50 % corrompu** |
- **Cadence innocentée** : respiration 5/20/200 ms, envoi caractère par caractère, appui/relâchement séparés → **aucune variante n'élimine le défaut** (le « par caractère » est même le pire).
- **Cause racine** : **bug connu et documenté du pipeline d'entrée du Bloc-notes redessiné de Windows 11** (rapports AutoHotkey, Stack Overflow, microsoft/terminal : rafales `SendInput`/`VK_PACKET` figées ou mises en buffer, corrélation rapportée avec le correcteur orthographique du Bloc-notes). Bug système/application réceptrice : on ne le corrige pas, on le contourne proprement.

### 3. Correctif implémenté — double chemin d'envoi automatique
1. **`src/phenix_voice/os_control/injector.py`** : nouveau chemin **« messages »** :
   - `send_text_via_messages()` : `WM_CHAR` envoyé par unité UTF-16 (paires de substituts pour les emojis hors-BMP) à la fenêtre focalisée (`GetGUIThreadInfo`), `WM_KEYDOWN/UP VK_RETURN` pour les sauts de ligne (`WM_CHAR '\r'` seul est ignoré par le Bloc-notes) ;
   - `send_backspaces_via_messages()` : `WM_KEYDOWN/UP VK_BACK` (un `WM_CHAR '\b'` est ignoré) ;
   - `choose_send_path()` : **`messages` si la classe de la fenêtre active est `Notepad`, sinon `sendinput`** ; surcharge pour diagnostic via variable d'environnement **`PHENIX_INJECTION_PATH`** (`sendinput` | `messages`).
2. **`src/phenix_voice/os_control/shadow_buffer.py`** : `_send_text`, `_send_backspaces` et `press_enter_key` routent selon le chemin choisi, avec **repli automatique sur `SendInput`** si la fenêtre focalisée est indisponible ; stats enrichies de `send_path`, `target_class`, `focus_hwnd`, `messages_fallback_reason` → visibles dans `logs/injection_trace.jsonl`.
3. **Validations** : Bloc-notes **12/12 puis 24/24** avec correctif (vs ~50 % avant), saut de ligne et emoji conformes ; corruption **reproduite à volonté** avec `PHENIX_INJECTION_PATH=sendinput` (preuve que la détection corrige) ; non-régression tkinter 24/24 et contrôle Win32 24/24 ; `pytest` → **4 passed, 3 deselected** ; démarrage réel de l'application (`--mute`, 30 s) OK ; trace d'injection écrite correctement.

### 4. Banc versionné + nettoyage automatique (`tools/injection_bench.py`, `tools/bench_web.html`)
- Modes : `tk`, `ed`, `np`, `fix` (variantes de cadence), `fix2` (variantes de chemin : `batch`/`wmchar`/`paste`/`wmkey`), `npp`/`nppw`, `lo`/`low`, `wordb`/`wordk`, `edge`/`chrome`/`brave`, `both` (défaut) + nombre d'itérations en 2e argument.
- Garde-fous : aucune injection si la fenêtre témoin n'est pas au premier plan ; presse-papier vidé avant chaque copie (copie ratée = `SKIP`, pas de faux échec) ; fenêtre de test ciblée par différence avant/après lancement (pas de capture d'une fenêtre existante) ; fermeture de la fenêtre de test en fin de série.
- **`sweep_test_apps()` en début ET fin de série** (demande utilisateur pour ne pas accumuler les processus) : fermeture des pages `PHENIX_WEB_TEMOIN` et `bench_npp.txt`, du Bloc-notes (douce puis `taskkill`), et des documents **sans titre** LibreOffice/Word — force uniquement si toutes les fenêtres de l'application sont des documents sans titre (aucun travail utilisateur).

### 5. Prochaine étape prévue
1. **Test utilisateur en direct** : dictée longue dans le Bloc-notes et dans d'autres applications, corrections (« Corriger ça », choix 1/2/3), « C'était une commande » ; vérifier `send_path` dans `logs/injection_trace.jsonl` (`messages` en Bloc-notes, `sendinput` ailleurs).
2. Suites du diagnostic ouvertes : segments reconnus mais non injectés (`dictation_empty` : `seg_20261111_145733`, `_145914`, `_150052`) et `select_word not_found` sur « ça corrigez ça ».
3. Correction sur textes longs (UI Automation/TextPattern + historique multi-segments, jusqu'à 9 alternatives), outils de rollback/purge, puis pipeline LoRA local DirectML.


---

## Session 8 — 11/12 Novembre 2026 (soirée & nuit) : « C'était une commande », formes orales des symboles, fenêtre de correction à 9 choix & fenêtre d'épellation séparée

### 1. Correctif « C'était une commande » (commit `9a1c4aa`)
- Les commandes à apostrophe (notamment **« C'était une commande »**) n'étaient reconnues que si le STT rendait l'apostrophe droite : la clé de comparaison dérivée (`command_keys`) ignore désormais apostrophes droites/typographiques et accents **sans jamais modifier les tables en français naturel** (règle de design confirmée : tolérance en mémoire uniquement, jamais persistée ni affichée).
- Tests : formes naturelles, dégradées, casse et ponctuation toutes acceptées.

### 2. Formes orales des symboles + règle « rien sans validation » (commit `ae44eb2`)
1. **Nouveau `src/phenix_voice/postprocess/symbols.py`** : tables FR naturelles (~25 formes cœur : virgule, point, point-virgule, deux-points, parenthèses, guillemets, tiret, espace insécable…) + formes **ambiguës** (euro, dollar, paragraphe, degré, copyright, pourcentage) ; index tolérants en mémoire ; substitution multi-mots à fenêtre glissante ; **typographie française contextuelle** (`% : ; ! ?` espacés des deux côtés, `€ £ § ® °` espace avant, `@` collé en contexte e-mail détecté) ; `SpokenFormStore` (`user_data/spoken_forms.json`) alimenté par le bouton **« 🔑 + Forme orale »** ; `spelling_symbol()` pour le mode épellation.
2. **Règle validée par l'utilisateur** : **« Choisir un/deux/trois » (voix OU clic) n'insère plus rien** — l'alternative est proposée **dans le champ** de correction, insertion seulement après **« Valider la correction »** / **[Appliquer la correction]** (l'utilisateur a toujours le droit de changer d'avis ou de se tromper). `apply_correction_choice()` est devenu une proposition loguée (`applied=False`).
3. `tests/test_symbols.py` (10 tests) → suite **19 passed, 3 deselected**.

### 3. Fenêtre de correction SÉPARÉE à 9 alternatives + barre 1240 px (commit `b8930a7`)
1. **9 alternatives** : STT `num_alternatives` 4→8 (second choix du runner-up, gratuit), arbitre `ranked_alternatives` plafonné à **9**, stockage `[:9]` (7 sites), `CHOOSE_MAP` étendu **« Choisir quatre…neuf »** (variantes « choix X / numéro X / choisir N »).
2. **Nouvelle classe `CorrectionWindow`** (`ui/hud.py`) : fenêtre Tool always-on-top sans vol de focus (`WA_ShowWithoutActivating`), grille **3×3** de boutons libellés échelonnés + infobulle texte complet, champ éditable, **[Appliquer la correction]**, 🔑 + Forme orale, bascule 🧠/🛡️ ; **✕ = annuler sans rien insérer** (`closeEvent` → `on_close` → `_close_correction_bar`). L'ancien volet embarqué dans la barre a été supprimé (moins de code, plus d'espace).
3. **Barre HUD 920→1240 px** : libellé **« 🛡️ Sans apprendre / Effacer »** entier (demande utilisateur), transcription affichée 85→110 car.
4. Tests + smoke offscreen (9 boutons, pré-rempli, callback de fermeture) → **22 passed, 3 deselected**.

### 4. Fenêtre d'ÉPELLATION séparée (commit `477f5d5`, demande validée le 12/11)
1. **Nouvelle classe `SpellingWindow`** (`ui/hud.py`, miroir de `CorrectionWindow`) + signaux HUD dédiés (`spelling_opened/closed/text_set/text_append`, tous thread-safe) :
   - **Depuis la correction** (« Mode épellation » ou nouveau bouton **[🔤 Épellation]** de la fenêtre de correction) : champ **pré-rempli avec le texte du souffle corrigé et modifiable**, lettres dictées **ajoutées** au texte (append, pas remplacement), **rien inséré dans l'éditeur avant validation** ; boutons [🗑 Vider] et [✅ Appliquer la correction].
   - **Hors correction** : accessible à tout moment, champ en **miroir lecture seule**, texte épelé inséré **directement dans l'éditeur cible** jusqu'à la sortie.
2. **Commandes restreintes** : garde de routage dans `_stt_worker_loop` — en mode épellation seules passent `DICTATION` (convertie alphabet radio), `EXIT_SPELLING`, `APPLY_CORRECTION` (si correction ouverte) et la sécurité (`MUTE/SLEEP/WAKE/HELP`) ; **toute autre commande est ignorée et journalisée** (`spelling_command_ignored`) — pas d'effet de bord caché.
3. **Sortie** : « Fin épellation », **« Passer en mode dictée »** / « Retour en mode dictée » (nouvelles formes dans `SPELLING_EXIT_COMMANDS`), ✕ de la fenêtre, veille vocale (F9/« Phénix repos ») et arrêt de l'application. **Décision** : la coupure micro (F8/« Couper Phénix ») **ne referme pas** la fenêtre — elle sert de pause et le mode reprend au réveil du micro.
4. **Clôture liée** : appliquer ou annuler la correction ferme aussi la fenêtre d'épellation ouverte depuis celle-ci (`_close_correction_bar` → `_exit_spelling_mode`).
5. Aide contextuelle mise à jour (dictée, correction, état épellation : liste des seules commandes écoutées).

### 5. Validations (12/11, nuit)
- `pytest -q tests/test_symbols.py tests/test_phase1.py tests/test_phase2.py tests/test_command_matching.py -k "not amd_gpu_transcription and not user_voice_calibration and not calibrated_12_commands"` → **25 passed, 3 deselected** (+3 tests : formes de sortie épellation, formes d'entrée, intentions autorisées en mode épellation).
- Smoke offscreen `smoke_hud.py` : 9 alternatives, pré-rempli, barre 1240, callbacks de fermeture, **fenêtre d'épellation** (pré-remplissage, édition, miroir lecture seule, append, sortie) → **OK**.
- Banc d'injection `tools/injection_bench.py` → **36/36 conformes, aucune corruption** (tk 24/24, Bloc-notes 12/12), balayage de début/fin de série OK.

### 6. Recherche « N souffles précédents » dans l'aide Dragon (consultation seule, 12/11 nuit)
- Source : `C:\Program Files (x86)\Nuance\NaturallySpeaking15\Help\fra\ProfessionalIndividual\Content` (pages HTML extraites, aucune copie de code — recueil de mécanique uniquement).
- **Réponse : Dragon ne compte pas en « souffles » mais en unités de texte, plafonné à 20.** Formes relevées : **« Sélectionner les <1-20> mots précédents »** (idem caractères / lignes / paragraphes ; variantes « arrière », « derniers »), **« Effacer les <2-20> mots précédents »**, « Effacer le dernier mot », « Sélectionner le dernier mot » ; « Effacer ça » / « Annuler ça » pour le dernier texte dicté.
- Correction ciblée : « Corriger ça », **« Corriger <texte> »**, **« Corriger de <texte> à <texte> »** (France), « Sélectionner ça » / « Sélectionner de X à Y », **« Epeler ça »** → fenêtre d'épellation.
- **Convergence** : l'option Dragon « Les commandes "Corriger" affichent la fenêtre d'épellation » valide notre implémentation du jour (fenêtre d'épellation ouverte depuis la correction).
- **Proposition Phénix (à valider)** : « Corriger les <N> souffles précédents » (N en mots 1…9, plafond 25 = capacité réelle du `deque` du `ShadowBuffer`) → texte des N derniers segments concaténé dans la fenêtre de correction ; validation → remplacement du bloc + fusion des segments. Reporté après le panneau « C'était une commande ».

### 7. Prochaine étape prévue
1. **Extension « N souffles précédents »** (correction aussi, pas seulement l'épellation) : se renseigner sur la mécanique Dragon via son **aide locale** (`C:\Program Files (x86)\Nuance\NaturallySpeaking15\Help\fra\ProfessionalIndividual`, consultation seule, aucune copie).
2. Panneau **« C'était une commande »** : liste des commandes triée par **proximité phonétique** dans la fenêtre de correction.
3. Test utilisateur en direct de la fenêtre d'épellation ; puis anomalies ouvertes (`dictation_empty` : `seg_20261111_145733`, `_145914`, `_150052` ; `select_word not_found`).
4. Correction sur textes longs (UI Automation + multi-segments) → Phénix Studio/rollback → pipeline LoRA local DirectML.

---

## Session 9 - 13 Novembre 2026 : Analyse forensique de la session du 12/11 soir, Étape 1 (cohérence : ponctuation auto + casse + classification texte/acoustique) & génération des 9 choix

### 1. Analyse forensique de la session de test du 12/11 soir (demande prioritaire de l'utilisateur — TERMINÉE)
- **Périmètre réel** : blocs 22h (47) + 23h (46) = **93 souffles** (le bloc « 21h » au format `fp` vient du **10/11**, exclu). Scripts dans `C:\Users\camille\AppData\Local\Temp\opencode\` (`scope_2223.py` + `analyze_*.py`), sources = `logs/dictation_debug.jsonl`, `logs/injection_trace.jsonl`, `logs/session_trace.jsonl`.
- **Dysfonctionnements confirmés** (rapport rendu à l'utilisateur) :
  1. **9 alternatives jamais atteintes** : distribution 1→12, 2→23, **3→50**, 4→5, 5→2, 6→1 (générateur = substitutions unitaires seules, seuil 0.04 → plafond ~3) ;
  2. **aucun signal « moins de 9 »** (grille de boutons `---` sans explication) ;
  3. **4 échecs d'épellation 23:32:13–24** : STT brut `"Veilk !"`, `"Make."`, `"Bank."` ×2 → prononciations NATO non transcrites en mots NATO (`text_to_nato_spelling` jette les mots inconnus) → `dictation_empty` ;
  4. **« Mode épellation, mode épellation. » raté (23:35:09)** : énoncé doublé → appariement exact cassé → classé `dictation` et **injecté comme texte** ;
  5. **`select_word not_found` ×2 (23:26:56)** : « Corriger ça, Corriger ça. » → même cause (énoncé doublé) ;
  6. **latence** : médiane **498 ms**, p90 673, max 969 ; 26/133 > 600 ms (souffles longs 6–7 s) ;
  7. **commandes ratées** : 22:36:30 « Écoute, » dictée ; 22:48:28 « A la ligne… » injectée comme texte (conf 0.52) ; 23:13:14–22 deux souffles vides ; 22:47:27 « Oups, c'est le fourger. » classée dictée.
  - **Sain** : 0 exception, 0 envoi partiel, bench Notepad 12/12, `revise_cmd` OK.
- **Report** : ces anomalies ouvrent le diagnostic de l'étape 2 (§ 5 ci-dessous).

### 2. Étape 1 — nouvelle couche `postprocess/coherence.py` (non suivie)
- **`strip_auto_punctuation`** : retire **TOUTE** ponctuation/symbole auto-ajouté par le modèle (séparateurs de chiffres `[.,:/]` protégés via placeholders `\x01`) ; seules les formes dictées (« virgule », « point »…) sont écrites. Fini « Comment vas-tu ? » → « ? » parasite et « ? ? ».
- **`adapt_chunk_to_context`** : casse intelligente — majuscule **uniquement** au début du texte, après retour à la ligne et après `. ! ? …` ; minuscule sinon ; espace de liaison ajouté seulement s'il manque (fin du « chaque souffle en majuscule » et du « mot.Nouveau »).
- **`is_textual_only_correction`** : classe une correction en **règle de texte** (ponctuation/casse/espace égaux après normalisation, `\W_` retiré + `casefold`, accents significatifs, vide → False) vs **erreur acoustique**.
- **Refactor `punctuation.py`** : `_format_core(mapped)` (cœur sans mutation d'état), `format_dictation(mapped, previous_text)` (contexte + mémorisation `_last_produced`), `format_alternatives(alts, previous_text, chosen_text)` (mêmes règles, choix retenu exclu, dédoublonnage `casefold`, **aucune mutation**) ; `process()` étape-5 délègue à `format_dictation`.
- **`main.py`** : `previous_text=recent_ctx` transmis au routeur ; nettoyage des alternatives juste après l'arbitrage via `dataclasses.replace` + `format_alternatives` (couvre les 3 sites `[:9]` en aval) ; classification des corrections : `kind="textual"` jsonl **sans WAV** + tag « ✏️ Corrigé — règle texte (pas d'apprentissage audio) » / « 🛡️ Corrigé SANS apprendre (règle texte) », acoustique inchangé (`kind="acoustic"`, snapshot + WAV).

### 3. 9 alternatives réellement atteintes + signal explicite
- **`stt/engine.py`** : nouveau helper **`build_alternatives(generated_tokens, runner_up_candidates, decode, main_text, num_alternatives)`** — substitutions unitaires d'abord (ratio décroissant), puis **combinaisons de DEUX substitutions** pour remplir la grille 3×3 ; dédoublonnage `casefold` ; `decode` injecté (testable sans GPU). Seuil runner-up **0.04 → 0.01**. Quota `num_alternatives` 8 → **9** (la grille fait 3×3).
- **`ui/hud.py`** : nouveau **`alt_count_label`** dans `CorrectionWindow` — **✅ 9/9 choix disponibles** (vert) / **⚠️ X/9 choix seulement — le système n'a pas trouvé plus d'alternatives pour ce souffle** (ambre) / **❌ 0/9 choix — aucune alternative trouvée : modifiez le champ à la main ou re-dictez la phrase** (rouge). Exigence « signaler quand il y a moins de 9 » donc satisfaite.

### 4. Validations (13/11)
- **`pytest -q tests/ -k "not amd_gpu_transcription and not user_voice_calibration and not calibrated_12_commands"` → 47 passed, 3 deselected** (+10 nouveaux : `tests/test_alternatives.py` ×5 sur `build_alternatives` — unitaires puis paires, quota 9, dédoublonnage/exclusion du principal, sans seconds choix, paires seulement si insuffisant ; `tests/test_coherence.py` +5 — `format_dictation` == sortie `process`, mêmes règles pour les alternatives, exclusion/dédoublonnage, pas de mutation du contexte, adaptation en milieu de phrase ; `test_phase1.py` r2 mis à jour → `" Je teste Phénix Voice.\n"`).
- **Smoke offscreen** : import `phenix_voice.main` + `is_textual_only_correction` + `build_alternatives` OK ; **`CorrectionWindow` réelle** : 3 alts → ⚠️ 3/9, 10 alts → ✅ 9/9 (plafonné), 0 alt → ❌ 0/9.

### 5. Roadmap validée par l'utilisateur (Option 1) & prochaine étape
1. ✅ **Étape 1** (ponctuation auto retirée + casse intelligente + classification texte/acoustique) — **ci-dessus**.
2. **Étape 2** : diagnostic d'épellation NATO (transcrire les 4 WAV `seg_20261112_233213/17/20/24.wav`, étendre les variantes NATO, prompt STT du mode épellation), fix énoncés doublés (« Mode épellation » ×2, « Corriger ça » ×2) + **commandes de navigation/correction en mode épellation** (curseur gauche/droite, suppr caractère — nouvelles intentions + injection de touches).
3. **Étape 3** : cohérence inter-souffles v1 complète (accords au 2ᵉ passage).
4. **Étape 4** : panneau « C'était une commande » trié par proximité phonétique.
5. **Étape 5** : corpus phonèmes / LoRA.
- Reporté : banc Tk à relancer avec l'accord de l'utilisateur (fenêtre témoin minimisée par erreur — SendInput exige le premier plan, ce n'est pas un bug).

### 6. Étape 2 engagée (13/11, suite) — diagnostic NATO + correctifs rapides (`8dbecbc`)
- **Diagnostic sur les 4 essais « Mike » (23:32:13/17/20/24)** : transcriptions `Veilk`/`Make.`/`Bank.`×2 (conf 0.15–0.55). **Hypothèse « décodage anglais » testée puis REJETÉE** : `language="en"` ne corrige rien (`Make.` reste `Make.`) et l'utilisateur rappelle que son accent français rendrait ce décodage non viable pour d'autres utilisateurs francophones. Décision : **rester en FR ; le vrai fix = étalonnage acoustique de SA prononciation (studio 26 lettres + LoRA étape 5)**. Le paramètre `language` reste dans `engine.py` (expérimental, documenté).
- **Les 2 commandes ratées n'étaient PAS des échecs STT** : `Mode épellation, mode épellation.` et `Corriger ça, Corriger ça.` transcrits **parfaitement** (conf 0.73/0.77) — c'est le **doublon** qui cassait l'appariement exact → texte envoyé en dictée / `select_word not_found`.
- **Correctifs implémentés + testés (59 passed, 3 deselected)** :
  1. **`collapse_repeated_utterance`** (`rules.py`, en mémoire, matching seul — texte dicté intact) : replie la répétition d'une séquence de mots (comparaison aussi sans accents) — répare « Mode épellation ×2 », « Corriger ça ×2 », « C'était une commande ×2 », « Fin épellation ×2 ».
  2. **Filtre « n'écouter que ce qui est utile »** : `spelling_from_result(raw, alternatives)` (`punctuation.py`) → conversion directe, puis recherche dans les **alternatives du STT** (ex. `M.` parmi les hypothèses de `Make.`), sinon **rejet explicite** affiché (`❌ Épellation non reconnue : « Bank. »` + log `spelling_rejected`) — **fini le silence `dictation_empty`**.
  3. **Tolérance phonétique NATO** : `_nato_fuzzy` (écart ≤ 1, mots ≥ 3 lettres, table restant en français naturel) — « Make. » → `m` ; « Bank. »/« Veil. » restent rejetés (écart trop grand → l'étalonnage tranchera).
- **Design validé (réponses utilisateur 13/11)** : « Rapides puis calibration » — prochaine pièce = **studio d'étalonnage des 26 lettres NATO avec la voix de l'utilisateur** (empreintes DTW, réutilise la mécanique de `AcousticCommandProtector`).
- **Contrainte de design ajoutée (utilisateur)** : le système ne doit JAMAIS dépendre d'un anglais sans accent ; cible = Francophones d'abord (dysarthriques ou non) → **tuning du modèle (LoRA) = fondement**, pistes alternatives à comparer à l'étape 5 (prompting FR+NATO, classifieur 26 lettres).

### 7. Recherche documentaire (13/11) — prosodie + méthodo d'entraînement, avant tout code
- **Demande utilisateur** : « utilise tes connaissances mais surtout fait des recherches sur Internet sur la prosodie et comment on entraîne un modèle vocal avant de coder quoi que ce soit ». **Zéro code écrit** pendant cette phase.
- **Vision d'entraînement validée par l'utilisateur** : corpus = **textes/phrases naturels dictés** (jamais une liste de phonèmes isolés — ergonomie + prosodie réelle), chaque texte contenant **plusieurs occurrences de chaque phonème** → alignement forcé puis **moyenne des occurrences** pour affiner le modèle. Alimente l'étape 5.
- **Sources clés consultées** :
  - **arXiv 2606.31722** (Adapting Foundation ASR to Dysarthric Speech, 08/2026) : locuteur unique, 92h + 8.8h corrections ; WER 128.4% → 15.8% (1.4h) → 10.7% (22.5h) → 9.7% (tout) ; **full FT > LoRA rank 8** ; Whisper > Qwen3-ASR ; outil de collecte **TEQST** ; corrections continues via app déployée.
  - **CBA-Whisper** (Interspeech 2025, tan90xx/CBA-whisper) : curriculum learning + AdaLoRA sur datasets dysarthriques.
  - **Diagnosis-aware fine-tuning** (Speech Communication 2026, S0167639326000415) : modèles par pathologie > pooling (−18.34 pts CER).
  - **Augmentation** : Bhat 2025 two-stage (speed/pitch/tempo/volume + « Dysarthric SpecAugment », S0010482525003051) ; TTS-aug Hermann Interspeech 2023 ; arXiv 2406.08568 ; Mengke 2026 (spec+speed toujours compétitif).
  - **LoRA bas-déf** : MDPI 15/24/13090 (LoRA > full FT en faible ressource, 3 langues) ; CbaLoRA (S0167639326000567).
  - **Alignement forcé FR** : **MFA 3.x** (montreal-forced-aligner.readthedocs.io, dictionnaires IPA FR dispo — mfa-models, WikiPron) ; état de l'art 2026 arXiv 2606.18466.
  - **Whisper fine-tuning best practices** : HF blog ; gel encoder bas + fine-tune couches hautes + decoder (Liu 2024) — mais geler le bas **dégrade** sur les petits modèles (6 couches) ; arXiv 2604.06507.
  - **Prosodie** : Speech Prosody 2026 (mai 2026) ; ponctuation pilotée par la prosodie (cho22b Interspeech 2022, Balalaika arXiv 2507.13563) ; prosodie réduite dysarthrie = marqueur de sévérité (ASHA, PMC11427746).
  - **Entraînement AMD** : **ROCm Windows preview natif** (AMD PyTorch Preview 25.20.01.14) → GPU training envisageable sur RX 5700 XT ; DirectML inference OK mais **training DirectML non fiable** ; ROCm Linux = alternative.
- **Choix d'architecture VALIDÉS par l'utilisateur (question 13/11)** :
  1. **Pipeline étape 5 = LoRA Whisper FR + MFA + augmentation** (gel encoder bas, couches hautes + decoder ; augmentation vitesse/hauteur/SpecAugment ; full-FT réévalué si corpus > ~10-20h).
  2. **Filet DTW 26 mots NATO conservé** : session studio = vos 26 mots NATO naturels (filet immédiat épellation) + textes naturels (corpus LoRA) — rien n'est perdu.
  3. **Validation ROCm Windows preview en premier** pour l'entraînement local (repli CPU/Colab si instable).
- **Rappel technique** : la « moyenne des occurrences » est réalisée par l'entraînement lui-même après **alignement forcé (MFA en local)** — pas de calcul manuel nécessaire.

---

## Session 10 - 14 Novembre 2026 : Studio mixte (prompts OTAN + corpus), filet acoustique d'épellation, commandes de casse & variantes d'accord via Lexique383

### 1. Recherche « comment font les systèmes existants ? » (demande utilisateur, avant code)
- **Demande** : « il faut peut-être importer un dictionnaire… renseigne-toi sur comment les systèmes de reconnaissance vocale existants font, on n'a pas besoin de réinventer la roue ».
- **Constat documenté** : les erreurs d'accord représentent **~11 % des erreurs de transcription ASR en français** (homophones « est/estes », « terminé/terminées ») — littérature ASR française (LREC 2008/2014, ESTER) : les systèmes traitent ça avec un **lexique morphologique forme → lemme → formes fléchies** (type FLEMM, Lexique, Lefff) pour rescorer/resynchroniser les hypothèses. Notre boîte « Corriger ça » fait la même chose, côté proposition plutôt que rescoring.
- **Choix validés par l'utilisateur (question 14/11)** :
  1. **Lexique = Lexique383** (base standard FR, ~140 000 formes fléchies + lemmes + genre/nombre + fréquences, licence **CC BY-SA 4.0**) plutôt que Lefff (plus lourd, sans fréquences) ;
  2. **Étendue = TOUS les mots inflectables** de la phrase, une seule substitution par proposition, classés depuis la fin, 9 max.
- **Limite GitHub rappelée à l'utilisateur** : 100 Mo/fichier (recommandé < 50), ~5 Go/dépôt — mais la vraie raison de ne pas importer le zip de 27 Mo : il contient 34 colonnes dont 4 utiles → **compilation**.

### 2. Lexique compilé dans le dépôt (172 Ko gzip / 713 Ko brut)
- **`tools/build_lexicon_accords.py`** : lit `Lexique383.tsv` (téléchargé depuis lexique.org, hors dépôt) et écrit **`src/phenix_voice/resources/lexique_accords.tsv`** : une ligne = une **famille d'accord** = formes réelles partageant (lemme, tronc d'accord retirant suffixes `ées/és/ée/é/es/eaux/aux→ail/x/s/e`, statut accentué du suffixe), classées par fréquence décroissante (`freqlivres+freqfilms2`), familles à une seule forme écartées. **28 776 familles**.
- **Validation par construction** : seules les formes RÉELLES du lexique sont proposées (« terminées » → terminé/terminée/terminés/terminées ; « cafée » n'existe pas → jamais proposé ; « année/années » groupe correct ; règle de statut accentué écarte « parle » quand le mot est « parlé »).
- **Attribution/licence** : `resources/README_Lexique383.txt` (source, auteurs, citations, recette de recompilation) + `resources/LICENSE-CC-BY-SA-4.0.txt` (texte intégral CC BY-SA 4.0, obligation de partage pour le compilat).

### 3. Nouveau module `postprocess/agreement.py` — variantes d'accord dans « Corriger ça »
- **Règle validée par l'utilisateur** : le texte dicté reste **correct par défaut** ; la boîte propose en PLUS **toutes les variantes d'accord réelles** du texte, même grammaticalement fautives au contexte près (« les conversations sont terminées » → terminé / terminée / terminés + « conversation » au singulier).
- `agreement_variants(text, max_variants=9)` : mots traités **depuis la fin**, **une substitution** par proposition, casse du mot d'origine conservée (`Terminées` → `Terminé`), préfixes d'apostrophe préservés (`d'accord` → `d'accords`), texte d'origine jamais redéclaré.
- `merge_agreement_alternatives(text, alts, max_total=9)` : variantes d'accord **en tête**, puis hypothèses STT, dédoublonnées, plafond 9.
- **Intégration `main.py`** (branche `DICTATION`, hors épellation, hors popup symbole) : `seg_alternatives = merge_agreement_alternatives(inject_text, …)` avant `inject_and_record` → `last.alternatives` alimente `open_correction_for_last` / `apply_correction_choice` sans autre changement.

### 4. `spelling_with_acoustic_net()` — le filet acoustique branché (code réparé)
- **`main.py`** : la fonction appelée depuis la branche épellation était **définie nulle part** (arbre cassé) — maintenant définie : `(protector, segment, raw_text, alternatives) → (texte, rejet, nato_hit)`. Ordre : **STT direct + alternatives** → **filet `protector.match_nato_letter`** (26 mots OTAN du studio) → **rejet explicite**. `nato_hit=(mot, distance)` journalisé en `spelling_acoustic_match`.
- **`audio/fingerprints.py`** (déjà édité dans l'arbre) : `nato_templates` séparé de `templates` (`cmd_*`), `match_nato_letter(audio)` (durée 0,2–2,5 s, seuil 0.16) + `_best_template_match` partagé.
- **`ui/calibration_studio.py`** (déjà édité) : `NATO_VOCABULARY` (26 mots → ids `nato_*`), `CORPUS_TEXTS` (12 phrases FR → `corpus_01..12`), `ENRICHED_PROMPTS` = **50 prompts** ; démarrage au **premier prompt non enregistré** (`_first_missing_index`) + bouton **« ⬅️ Précédent »** (`_prev_current`, désactivé au premier).

### 5. Commandes de casse en mode épellation (orthographe naturelle, « s » muet)
- **`punctuation.py`** : table `_CASING_COMMANDS` + `spelling_casing_command(raw, alternatives)` → `upper_next` (« Majuscule »), `lower_next` (« Minuscule »), `upper_all` / `lower_all` (« Tout en majuscules/minuscules »), `reset` (« Fin majuscules/minuscules », « Fin des … »). **Formes singulier ET pluriel listées explicitement** (décision 13/11 : le « s » est muet, aucune dépendance à l'orthographe du STT) ; normalisation casse + ponctuation de fin (`Majuscules !`), alternatives du STT vérifiées aussi.
- **`SpellingCasingState`** (même fichier) : commande ponctuelle appliquée à la **prochaine production contenant une lettre** (espace/chiffre ne la consomme pas), mode persistant jusqu'à « Fin … »/sortie, la ponctuelle prime sur le persistant, entrée/sortie du mode remettent à zéro.
- **`main.py`** : état `self._spelling_casing`, détection **avant** la conversion NATO (les commandes de casse ne produisent aucun texte : log `spelling_casing_command` + accusé affiché + `continue`), application sur le texte épellé, **aide** du mode épellation enrichie (ligne « Casse »).

### 6. Validations (14/11)
- **Suite complète : `101 passed, 3 deselected`** (avant = 63) — +38 tests :
  - `tests/test_agreement_variants.py` ×10 (exemple utilisateur exact, ordre depuis la fin, casse, aucun mot inventé, apostrophes, plafonds, merge) ;
  - `tests/test_spelling_casing.py` ×11 (singulier/pluriel, min/max symétriques, sortie, alternatives, machine à états) ;
  - `tests/test_spelling_recognition.py` +5 (`spelling_with_acoustic_net` : priorité STT sans solliciter le filet, repli OTAN, rejet, silence, rattrapage STT vide) ;
  - `tests/test_nato_acoustic_net.py` ×5 (routage `nato_`/`cmd_`/`corpus_`, match auto-sur-même-voix + conversion `Mike`→`m`, durées hors fenêtre) ;
  - `tests/test_calibration_studio.py` ×6 (26 + 12 + 50 prompts uniques, premier manquant, navigation précédent).
  - Échec révélé puis corrigé au passage : une alternative STT contenant une **lettre isolée** (« d » de « d'utile ») est acceptée à raison (comportement voulu pour « M. ») — données de test ajustées.
- **Smoke offscreen** (`smoke_casse_accords.py`) : variantes de l'exemple exact, commandes de casse, **`CorrectionWindow` réelle ouverte avec 6 propositions** (4 accord + 2 STT, libellé ⚠️ 6/9), `SpellingWindow` append miroir → **SMOKE OK**.
- **Rappel** : pour que le filet OTAN fonctionne en conditions réelles, il faut **enregistrer les 26 prompts `nato_*`** dans le studio (manifest `user_data/calibration/` — actuellement aucun `nato_`/`corpus_`).

### 7. Prochaine étape prévue
1. **Étape 2 (reste)** : enregistrement studio par l'utilisateur (26 mots OTAN + 12 phrases) ; **commandes de navigation en mode épellation** (curseur gauche/droite, suppr caractère — nouvelles intentions + injection de touches).
2. **Étape 3** : cohérence inter-souffles v1 complète (accords au 2ᵉ passage) + prosodie → ponctuation.
3. **Étape 4** : panneau « C'était une commande » trié par proximité phonétique.
4. **Étape 5** : MFA + LoRA (choix validés 13/11), ROCm Windows preview en premier.

---

## Session 11 - 14 Novembre 2026 (après-midi) : Test complet utilisateur, purges, analyse forensique & 5 correctifs (`79149e1`)

### 1. Test complet de l'utilisateur (12:15–13:00, Notepad++)
- **Texte dicté reconstruit** depuis `logs/injection_trace.jsonl` (script `$TEMP/opencode/reconstruct_dictation.py`) : retour d'expérience détaillé avec artefacts STT (« goiches ch'il », « Pizdir », « Véronique. » pour « au repos »…).
- **Précisions recueillies via l'outil `question`** (5 défauts clarifiés, cf. §3) ; vérifié : « Corriger ça » = 12 reconnaissances/exécutions dans la session (y compris déformé « Grégale ça »), le mode épellation rejette explicitement, le filet OTAN absent faute d'enregistrement `nato_*`.

### 2. Purges demandées par l'utilisateur (remise à zéro avant nouveau système)
- **`user_data/corrections_learned/` vidé** (8 WAV + `corrections_log.jsonl`) : l'utilisateur repart à zéro avec le nouveau système de correction (variantes d'accord, casse, 9 choix) ; la matière première LoRA des anciennes « Corriger & Apprendre » est abandonnée volontairement.
- **Conservés** : `user_data/learned_rules.json` (formes orales de commandes) et `user_data/snapshots/` (copies de sauvegarde) — demandes explicites non incluses.
- Clarifié avec l'utilisateur : **aucun entraînement n'est possible aujourd'hui** (étape 5 non implémentée : ni MFA, ni LoRA, ni script ; corpus trop maigre de toute façon) — le studio ne fait qu'enregistrer.

### 3. Analyse forensique → 5 causes racines (exploration en sous-agent, rapport `ses_e26008fe…`)
| # | Symptôme remonté | Cause racine localisée |
|---|---|---|
| 1 | Espace avant la virgule (` ,il y a…`) | `shadow_buffer.replace_last` réajoutait l'espace initial **sans tester** `NO_SPACE_BEFORE` (constante déjà existante dans `coherence.py`) |
| 2 | Épellation toujours insérée en fin (clic au milieu ignoré) | `SpellingWindow.append_text` = concaténation + `setText` ; aucun `cursorPosition()`/`insert()` côté UI, `main.py` réécrivait tout `proposed` en fin |
| 3 | « espace » non reconnu + espace manuel ajouté entre 2 mots épelés supprimé au souffle suivant | (a) `NATO_SPACE_TOKENS` en correspondance **exacte** sans tolérance (contraire aux 26 lettres) ; (b) chaîne de 4 `.strip()` destructeurs (`main.py` ×3, `hud.py` ×1) puis réécriture totale du champ |
| 4 | 🔑 « Forme orale » ne fait rien (log `spoken_form_added ok:false` ×2 pour « Birgule, ») | `SpokenFormStore.add` refuse tout texte sans clé alphanumérique : `command_keys(",")` = `[]` (ponctuation réduite à des espaces dans `rules.py`) |
| 5 | « Couper Phénix » → STT `Coupé Phoenix` injecté en dictée alors que l'empreinte DTW `cmd_couper_phenix` matchait | `plausibility.py` : override DTW conditionné à `acoustic_confidence < 0.45` — la confiance STT (0.8) primait sur la voix enregistrée |

### 4. Décision utilisateur : filet DTW = priorité absolue
- Validé par `question` : **si `acoustic_fp_match is not None`, le DTW gagne toujours** (le seuil de distance DTW de `match_command` filtre déjà les faux positifs ; segments 0,25–1,85 s, distance ≤ 0,16).

### 5. Implémentation en 3 sous-agents parallèles (fichiers strictement découplés)
- **Agent A (défauts 1 + 4)** : `shadow_buffer.py` import `NO_SPACE_BEFORE` + test `formatted_new[:1]` (pas d'`IndexError`) ; `rules.py` `command_keys` : la branche de repli accepte un signe non vide comme clé (round-trip add→`_build_index`→`_substitute` vérifié sur tous les usages — `punctuation.py`/`symbols.py` non impactés, entrées de tables = phrases FR). Messages HUD existants déjà exacts (succès/refus).
- **Agent B (défauts 2 + 3)** : `hud.py` +118/−23 — `spell_edit.insert(chunk)` sous drapeau programmatique, positions de curseur **maintenues en thread GUI** (le worker STT ne lit que des `int`, `active_insert_position()`), signaux `Signal(str, int)` avec sentinelle `-1` = conserver ; fonction pure `insert_chunk_at_cursor()` testable sans contrôleur ; les 4 `.strip()` du flux épellation/correction → `strip("\r\n")` (les strips d'application vers le document et `coherence.py` **conservés** — dictée normale inchangée) ; bonus `_nato_space_fuzzy` (famille « espace »/« space » seule : écart ≤ 1 ou pluriel à racine exacte — **découverte : `distance("espas","espace") = 2`**, d'où le 2ᵉ critère ; normalisation « es pace » → « espace »). Piège PySide6 : `cursorPositionChanged` transmet **(ancienne, nouvelle)**.
- **Agent C (défaut 5)** : `plausibility.py` — bloc DTW **court-circuit en tête** d'`arbitrate()` (avant confusions phonétiques, alternatives, énoncé court), condition réduite à `acoustic_fp_match is not None` ; `adaptation_reason` DTW conservé ; commentaire documentant le risque dictée longue (écarté par le filtre durée/distance).
- **Non traité (signalé)** : STT rendu **vide** + match DTW → toujours ignoré (`return empty` avant le bloc DTW, comportement inchangé) — à décider.

### 6. Validations
- **Suite : `131 passed, 3 deselected`** (101 → 131, +30 tests : `test_shadow_spacing` ×4, `test_symbols` +2, `test_spelling_cursor` ×14, `test_space_token_fuzzy` ×6, `test_phase2` +4) — relancée par la session parente après intégration des 3 agents.
- **Smoke offscreen `smoke_fix5.py`** : insertion au milieu `aXbc`, espace final conservé, forme orale `,` acceptée, arbitre DTW avec conf 0.85 → « Couper Phénix », `CorrectionWindow` réelle → **SMOKE OK**.
- **Commit `79149e1` poussé** (11 fichiers, +706/−46).

### 7. En parallèle : inventaire de l'aide Dragon (sous-agent en cours)
- CHM extraits dans `$TEMP/opencode/dragon_help/` (`cmd_browser.chm` = navigateur de commandes + `tagent_fra.chm` = aide FR, 224 pages) via 7-Zip → rapport `[DÉJÀ]/[PARTIEL]/[ABSENT]` en attente, servira de base à la discussion **lexique multi-langues / SQLite** ouverte par l'utilisateur (ma position : inutile pour le lexique d'accords chargé en mémoire, pertinent probablement à l'étape 5 — phonétique/fréquences/écritures concurrentes).

### 8. Prochaine étape prévue
1. Rapport inventaire Dragon → discussion fonctionnalités + lexique/langues (choix utilisateur).
2. **Étape 2 (reste)** : enregistrement studio (26 `nato_*` + 12 `corpus_*`) ; navigation en mode épellation (curseur/suppr — le clic-au-curseur est fait, il manque les commandes vocales de navigation).
3. Étapes 3 → 4 → 5 (LoRA).

---

## Session 12 - 15 Novembre 2026 : Inventaire complet de l'aide Dragon 15 (rapport `docs/INVENTAIRE_DRAGON_15.md`)

### 1. Contenu du rapport
- **210 fonctionnalités** de Dragon NaturallySpeaking 15 Pro (FR) inventoriées sur **8 thèmes** (Dictée/transcription 23 · Correction/sélection 22 · Contrôle Windows/souris/clavier 50 · Mise en forme 19 · Applications métier & Web 34 · Vocabulaire/apprentissage 20 · Commandes personnalisées/Explorateur 24 · Ergonomie/barre/aide 18), chacune notée `[DÉJÀ]` / `[PARTIEL]` / `[ABSENT]` avec commande exacte + 1 ligne de description + 1 ligne d'état Phénix.
- **Sous-section dédiée « Correction/sélection par citation de texte »** : mécanisme de fond sans OCR (Contrôle total du texte = modules compatibilité `dgn*.dll`/`web_ie.dll` + **MSAA/Active Accessibility**), recherche du fragment dans le texte réel à partir du curseur, **plafond 70 caractères**, options sens de recherche / menu↔épellation, numérotation des instances, et confirmation que **Google Docs/Word Online sans module = `« Corriger <mot> »` impossible** → dépendance UIA avérée.
- **Top 14** des fonctionnalités absentes désirées + 2 absences **volontaires** (Boîte de dictée, mode caché).
- Sources : aide FR installée (291 `.htm` / 288 exploités) + CHM extraits `$TEMP/opencode/dragon_help/` (224 `.htm`, 158 stubs) ; 943 formes de commandes indexées. **Consultation seule, tout reformulé — aucun texte Nuance recopié.**

### 2. Priorités qui sortent du rapport
1. **Citation de texte via UIA (`« Corriger <texte> »` / `« Sélectionner <texte> »`)** — le cahier la promet (Module 1), la couverture `TextPattern`/`ValuePattern` n'est **pas confirmée** : priorité n°1.
2. **« Corriger N segments précédents » (« N souffles »)** — Dragon n'a aucune équivalence (uniquement unités de texte) : innovation Phénix **à valider avec l'utilisateur** avant implémentation.
3. **Étape 2 studio (enregistrement 26 `nato_*` + 12 `corpus_*`) reste le bloqueur** du filet acoustique — rien de nouveau sur ce point.

### 3. Note de positionnement
- Le journal est resté en l'état : cette entrée est placée **en toute fin de fichier** (après Session 10, physiquement dernière), conformément à la consigne « à la fin du fichier ».

---

## Session 13 - 15 Novembre 2026 (après-midi) : Diagnostic forensique des 2 échecs du test, fixes « fragment » + « curseur partagé », remontée de l'étape 5

### 1. Diagnostic forensique — session `session_20261115_114624` (11:46–12:13)
Deux échecs répertoriés par l'utilisateur, diagnostic mené sur `logs/injection_trace.jsonl` + `logs/dictation_debug.jsonl` (croisement chronologique par `clock`/`ts` ; scripts `$TEMP/opencode/diag_15*.py`).

**Échec A — formes orales ajoutées mais jamais appliquées :**
- `spoken_form_added ok:True ×2` (11:49:59 / 11:50:04) : `heard` = **la phrase entière** « Je teste une fois de plus mon application Bergune. » / `written` = la même phrase **sans le dernier mot** (l'utilisateur avait supprimé le mot).
- La phrase n'a **jamais été rejouée** à l'identique ensuite (vérifié dans tous les logs) ; tentative « Berghine, » à 12:02:59 **détournée en « Au repos »** (faux positif DTW, conf 0.43 acceptée) ; « Virgule, » → « virgule ».
- **Cause = granularité** : la clé était la phrase entière → déclenchement impossible en pratique (l'utilisateur attend le déclenchement sur le FRAGMENT).

**Échec B — clics/curseur ignorés :**
- Chronologie : 11:59:34 entrée épellation (curseur en fin du pré-rempli), 11:59:42 clics Correction **puis** Épellation, 11:59:46 insertion du « d » dicté **en fin** (« …Davidine » → « Davidined »), 12:00:07-09 **4 clics** sur Épellation → 12:00:24 « Davidinedd » encore en fin.
- **Repro QTest hors écran** (`$TEMP/opencode/repro_click.py`) : le clic dans `spell_edit` **est** bien suivi (curseur tracké), mais le clic dans `correction_edit` **pendant que l'épellation est ouverte** était **ignoré** (`active_insert_position()` ne lit que le champ épellation).
- **Géométrie** : champ `spell_edit` = bande de **30 px sur 192 px** (titre 52 px, instructions 52 px) ; fenêtre Épellation posée **juste sous** la fenêtre Correction (gap 13 px) → clics probables ratés sur le titre/labels. Limite du diagnostic : `target_window` dans les logs = fenêtre **active** au moment du clic (`profile/snapshot.py`), jamais le widget visé.
- Anomalies constatées au passage : espaces surnuméraires **confirmés corrigés** par l'utilisateur ; `replace_last` positionné correctement dans les traces.

### 2. Fixes implémentés (2 sous-agents parallèles, fichiers découplés)
**Fix A — forme orale = fragment par diff** (`postprocess/symbols.py`, `main.py`, `tests/test_symbols.py`) :
- `split_spoken_fragment(heard, written)` : alignement jeton à jeton (préfixe puis suffixe communs, comparaison normalisée via `command_keys` par jeton) → ne garde que la partie qui change : « … application Bergune. » / « … application Berghine » → (`Bergune.`, `Berghine`).
- `SpokenFormStore.add` : candidats ordonnés **[fragment, phrase entière]** (repli si fragment non exploitable, ex. suppression pure du mot = cas du 15/11), gardes inchangées, nouvel attribut `last_recorded`.
- `add_spoken_form_from_correction` : message HUD + log `spoken_form_added` enrichis de `form_heard`/`form_written` (le fragment **réellement enseigné** est affiché).
- +5 tests → `test_symbols.py` = **17 passed**.

**Fix B — curseur partagé + champ agrandi + log des clics** (`ui/hud.py`, `main.py`, `tests/test_spelling_cursor.py`) :
- `_shared_insert_pos` : posé par **tout** `cursorPositionChanged` des deux champs (clic OU réécriture programmatique) → `active_insert_position()` le retourne en priorité = **le dernier champ touché fait foi** (les deux champs sont des miroirs du même texte en attente) ; le clic dans la fenêtre Correction n'est plus ignoré.
- Nouveau `eventFilter` du HUD installé sur `spell_edit`, `correction_edit` et les 2 fenêtres → signal `edit_field_clicked(field, cursor)` → log `edit_field_clicked` (`epellation`/`correction`/`fenetre_epellation`/`fenetre_correction`) = diagnostic de clic à distance pour la prochaine session.
- `SpellingWindow._build_ui` : `spell_edit` remonté en **indice 0** du layout + `setMinimumHeight(60)` (30 → 60 px, décision « champ agrandi ») ; champ Correction intact.
- +5 tests → `test_spelling_cursor.py` = **19 passed**.

### 3. Décisions utilisateur (questions 15/11)
1. **Formes orales = « un MOT isolé »** (option 1 validée) + grande idée exprimée : pouvoir **sélectionner des parties de souffle (ou des mots de deux souffles différents)** pour corriger exactement ce qu'on veut → exige un système de **reconnaissance d'un texte même s'il n'a pas été dicté** (hors fragments) → **chantier à part, indexé avec la citation UIA** (ne change pas le travail immédiat).
2. **Curseur = « les deux champs + champ agrandi »** (option validée) — implémenté intégralement.
3. **« Corriger ça » Dragon-like** : si une **sélection existe dans le document** (même sans rapport avec le dernier souffle) → « ça » = la sélection ; sinon « ça » = le dernier souffle. **« Corriger \<texte\> »** (nommer un texte n'importe où + **gestion des occurrences** si plusieurs) = nécessite la reconnaissance de texte hors limites → **UIA TextPattern**.
4. **Priorité** : « Corriger \<texte\> » placé **APRÈS l'entraînement** (l'utilisateur a demandé la remontée de l'étape 5 en raison de la fatigue → reconnaissance dégradée).

### 4. Nouvel ordre de roadmap (validé)
1. ~~Fixes des 2 échecs du 15/11~~ → **FAIT (cette session)**.
2. **Étape 5 — entraînement du modèle (REMONTÉE en tête des tâches restantes)** : validation ROCm Windows preview → alignement forcé MFA → corpus de textes naturels dictés → LoRA Whisper FR.
3. **Étape 2 (reste)** : enregistrement studio (26 `nato_*` + 12 `corpus_*`) + navigation vocale en mode épellation — *les sessions d'enregistrement peuvent être regroupées avec celles du corpus d'entraînement*.
4. **« Corriger ça » (sélection sinon dernier souffle) + « Corriger \<texte\> » (citation UIA, occurrences)** — après l'entraînement, conformément au choix 15/11.
5. Étapes 3 → 4.

### 5. Validations
- **Suite complète : `141 passed, 3 deselected`, exit 0** (baseline 131 → +10 tests des 2 fixes).
- **Repro clic après fix** : champ `spell_edit` à `y=8, h=60` ; clic dans le champ Correction avec épellation ouverte → position active = **43** (au lieu de 6 avant) ; insertion au bon endroit.
- **Smoke `smoke_fix5.py` offscreen : SMOKE 5 CORRECTIFS OK** (exit 0).
- Aucune régression des 5 correctifs du matin (`79149e1`).
- **Commits** : code+tests = **`cc2c4e5`** ; docs (ce journal + `PROMPT_REPRISE.md` §4/§4bis roadmap réordonnée) = commit suivant ; push des deux en fin de session.

### 6. Anomalies ouvertes / restes signalés
- **DTW faux positif** : « Berghine, » → « Au repos » (conf 0.43) — à surveiller (le filet DTW reste prioritaire par design, décision 14/11).
- **Reste non traité du matin** : STT rendu **vide** + match DTW toujours ignoré (`return empty` avant le bloc DTW) — **décision utilisateur en attente**.
- Erreurs STT du 15/11 à resouler par l'étape 5 : « Bergune », « Tasha à fer », « ma diction… », latence médiane 498 ms / p90 673.

### 7. Validation ROCm Windows sur la RX 5700 XT (étape 5, premier bloqueur) — **SUCCÈS**
- **Installation isolée** (le `.venv` DirectML d'inférence **n'a pas été touché**) : venv uv séparé `%TEMP%\opencode\venv-rocm` (Python 3.11.9) + `uv pip install --index-url https://stable.repo.amd.com/rocm/whl-next/ --index-strategy unsafe-best-match "torch[device-gfx1010]==2.14.0+rocm10.1.0"` → `torch 2.14.0+rocm10.1.0`, `rocm-sdk-core/device-gfx1010/libraries 10.1.0` (~1,5 Go). Le pin `+rocm10.1.0` force le bon wheel (l'index AMD héberge aussi torchvision/torchaudio si besoin).
- **Support officiel** : la RX 5700 XT (RDNA1, `gfx1010`) est dans les wheels **multi-arch AMD** depuis ROCm 7.13 → **ROCm 10.1.0 stable (10/2026) la couvre nativement** ; aucun `HSA_OVERRIDE_GFX_VERSION` nécessaire ; pilote Adrenalin `32.0.21045.16010` compatible.
- **Résultats du banc (`$TEMP/opencode/test_rocm.py`, exit 0)** :
  - `torch.cuda.is_available() = True`, **HIP 7.16.26385**, GPU = AMD Radeon RX 5700 XT, arch `gfx1010:xnack-`, **VRAM 8.6 Go**, **bf16 = supporté** ;
  - matmul **fp16** 4096² : 35,81 ms (**3,84 TFLOPS**) ;
  - **SDPA + backward** : OK (grads alimentés) ;
  - **AdamW × 20** (proxy pas LoRA) : 12,3 ms/step, pic mémoire **0,33 Go** ;
  - **bloc Transformer type Whisper** (d_model 1024, fp16, 1500 jetons = fenêtre 30 s) + backward : **429 ms, pic 1,05 Go**.
- **Verdict** : la carte est **apte à l'entraînement LoRA** prévu au 13/11 (gel encoder bas, couches hautes + decoder) — le LoRA sur Whisper Large-v3-Turbo (809 M) tient dans 8,6 Go ; le full fine-tuning des ~3 B reste hors budget (confirmé). L'utilisateur notait « carte graphique moyenne » : le plan validé (LoRA + augmentation légères) est précisément dimensionné pour ça.
- **Reprise exacte** : `venv-rocm\Scripts\python.exe $TEMP/opencode/test_rocm.py` ; prochain jalon = banc LoRA réel (`transformers` + `peft` + `accelerate` dans `venv-rocm`) puis corpus MFA.

### 7bis. Banc LoRA de bout en bout (`tools/lora_bench.py`) — **SUCCÈS**
- **Stack installée dans `venv-rocm`** (venv d'inférence `.venv` intact) : `transformers 5.23.0`, `peft 0.21.3`, `accelerate 1.15.0`, `numpy`, `tiktoken`, `safetensors`.
- **Poids PyTorch téléchargés une fois** : `openai/whisper-large-v3-turbo` safetensors (~1,6 Go, cache HF `models--openai--whisper-large-v3-turbo`). Réponse à la question de l'utilisateur : les formats **ONNX déjà présents** (`models/cache/…encoder_fp16_dynamic.onnx` 1,2 Go + cache `onnx-community`) restent **le chemin d'inférence DirectML de l'app** — un export ONNX est un graphe figé, sans différentiation, donc **inutilisable pour entraîner** ; le safetensors est la matière première du LoRA (téléchargement unique, réutilisé pour tout l'entraînement). À l'issue de l'entraînement, l'adaptateur sera fusionné puis **ré-exporté en ONNX** pour remplacer le fichier d'inférence.
- **Forme du modèle** : 808 878 080 params au total ; **128 bandes mel** (large-v3, pas 80 — erreur corrigée) ; vocab 51 865 ; batch synthétique `input_features (1, 128, 3000)` (Whisper impose 3000 trames = 30 s, tout segment réel est paddé → coût par pas constant) + `labels randint(0, 51865, (1, 44))`.
- **Bug PEFT 0.21 ↔ transformers 5.23 (corrigé par shim)** : `PeftModelForSeq2SeqLM.forward` transmet toujours `input_ids=None`/`inputs_embeds=None` alors que `WhisperForConditionalGeneration.forward` est en `input_features` → les valeurs tombent dans `**kwargs` jusqu'à l'appel du décodeur (`modeling_whisper.py` l.962-971) qui reçoit déjà `input_ids=` en nommé → `TypeError: got multiple values for keyword argument 'input_ids'` (**ni le checkpointing ni son absence ne changent rien** — vérifié). Shim dans `tools/lora_bench.py` : wrapper sur `model.get_base_model().forward` qui poppe ces deux clés si `None` (commenté « à supprimer dès que l'amont corrige »).
- **Résultats (exit 0, 5 pas chronométrés après 1 pas de chauffe)** :
  - modèle chargé en 2-4 s (cache local) ; LoRA `q_proj/v_proj` r=16 α=32 : **3 276 800 params = 0,40 %** entraînables, le reste gelé ;
  - **fp32 + checkpointing : 9,19 s/step, pic 11,39 Go** ; sans checkpointing : 9,14 s / 11,39 Go (le checkpointing ne change rien ici — mémoire dominée par les poids/allocateur ROCm, pas les activations) ;
  - **poids gelés en bf16 (`--bf16-weights`) : 6,46 s/step (−30 %), pic 10,12 Go / réservé 10,54 Go** — configuration de référence fenêtre 30 s ;
  - perte synthétique décroissante (12,6 → 11,2 sur 5 pas), normes de grad ~10-12 (clip 1.0 actif).
- **Patch variable-length (`--frames < 3000`) — levier décisif (mesuré 16/11)** : Whisper impose 3000 trames (check strict `modeling_whisper.py` l.609-613) et calcule les positions pour 1500 jetons (l.619) ; le banc assouplit les 2 points (conv1 s=1, conv2 s=2 → jetons = trames/2, trames paires). **Les utterances réelles font 3-10 s, pas 30 s** — sans ce patch tout segment serait paddé à 3000 et coûterait le prix d'une fenêtre pleine :
  - **500 trames (5 s) batch 1 : 0,44 s/step, pic 2,33 Go** (vs 6,46 s / 10,12 Go en 30 s) → **×15** ;
  - **500 trames batch 8 : 2,21 s/step, pic 6,31 Go, ~13 019 segments/heure** — **meilleure config mesurée** ;
  - 500 trames batch 12 : 4,66 s/step (9 265/h) ; batch 16 : 7,89 s (7 299/h) — au-delà de 8 la parallélisation recule ;
  - 1000 trames (10 s) batch 4 : 2,51 s/step (5 747/h) ; batch 8 : 10,59 s (2 720/h, OOM en fin de run) ;
  - **batch > 1 en 30 s padde = OOM** (batch 2 : 14,04 Go alloués, `torch.OutOfMemoryError`) — la WDDM autorise un débordement en mémoire partagée mais impose une limite dure (~13-14 Go déclarés) ;
  - **projection corrigée : 2 000 segments de ~5 s ≈ 9 min/époque** (batch 8, 13 019 seg/h) au lieu des 3,6 h en fenêtre 30 s padée — un entraînement de quelques heures couvre plusieurs époques sur corpus réel.
- **Limite connue** : l'allocateur ROCm déclare 10-11 Go sur 8,6 Go de VRAM physiques en fenêtre 30 s (débordement mémoire partagée WDDM — la pilote affiche 8,6 Go occupés / 0 libres, la doc AMD avertit que les process peuvent utiliser la mémoire système au-delà de la VRAM). Aucun OOM ni ralentissement observé en 30 s ; en segments 5-10 s on reste à 2,3-6,3 Go, largement dans les clous. **Config retenue pour l'entraînement réel : bf16 + frames ~500-1000 + batch 8**.
- **Reprise exacte** : `$env:PYTHONIOENCODING='utf-8'; & "$env:TEMP\opencode\venv-rocm\Scripts\python.exe" tools\lora_bench.py --steps 4 --bf16-weights --frames 500 --batch 8` ; options : `--steps N`, `--frames <pair>`, `--batch N`, `--bf16-weights`, `--no-checkpointing`.
- **Prochain jalon étape 5** : corpus de textes naturels dictés → alignement MFA local → script d'entraînement LoRA réel (réutiliser le shim + patch variable-length + config bf16/batch 8 du banc) → fusion + ré-export ONNX.

### 8. Décisions produit 16/11 : exigence de manuel (lecture initiale + adaptation ≤ 1 h/1 h 30) + adaptation « au fil de l'eau » en phase 2
- **Exigence validée par l'utilisateur — contenu du MANUEL (pas un objectif interne)** : le manuel doit **prévenir l'utilisateur** qu'avant de pouvoir utiliser correctement le produit il devra : (1) effectuer une **lecture initiale** — durée à estimer plus tard — puis (2) **laisser le système s'adapter à sa voix**. **Contrainte forte : ce temps d'adaptation, surtout, ne doit pas dépasser 1 heure (1 h 30 au maximum)** — « on ne doit pas demander à l'utilisateur d'immobiliser son poste pendant trop longtemps ». Reformulations de l'utilisateur le 16/11 : d'abord « le mieux possible » (et non « le moins possible »), puis clarification du statut (contenu du manuel, pas objectif chiffré) et de la borne (1 h, 1 h 30 max sur l'immobilisation du poste).
- **Faisabilité chiffrée (borne de 1 h/1 h 30)** : 20 min de dictée ≈ 1 200 s de parole ≈ 240 segments de 5 s → au débit mesuré (13 019 seg/h, config bf16 + batch 8) = **~1 min par époque** ; même avec MFA, augmentation et plusieurs époques, le total reste très en dessous de l'heure — la contrainte d'immobilisation est large.
- **Phase 2 — adaptation au fil de l'eau (demande utilisateur)** : consommer en continu les échantillons déjà collectés par la correction « Corriger & Apprendre » (Action A → `user_data/corrections_learned/` : WAV + `corrections_log.jsonl`, `main.py::_save_learned_correction_sample`) pour réentraîner périodiquement l'adaptateur LoRA (fin de session ou après N corrections), avec les snapshots existants (`snapshot_manager.create_snapshot("avant_correction")`) comme garde-fous anti-dérive.
- **État exact du « déjà fait »** : la **collecte** des échantillons d'apprentissage est **en place et testée** (séparateur texte/acoustique `is_textual_only_correction` — une correction de ponctuation/casse ne pollue jamais l'apprentissage audio) ; la **boucle d'entraînement qui consomme cette collecte n'a jamais existé** (le LoRA réel n'était pas fait — c'est l'étape 5 en cours). Le cahier des charges (Module 3) et la roadmap (`PROMPT_REPRISE` §4) ont été mis à jour en conséquence.

### 9. Corpus d'étalonnage créé (sous-agent linguiste-phonéticien/orthophoniste) — 16/11
- **Demande utilisateur** : créer un corpus de phrases naturelles couvrant tous les phonèmes FR, utile aux voix atypiques (pas seulement dysarthriques) sans dégrader la voix standard. Sous-agent `general` lancé en rôle **linguiste-phonéticien spécialiste en orthophonie/troubles de la parole** → **livré, validé**.
- **Livrables** (non commités au moment de la demande, puis validés) :
  - `docs/CORPUS_ETALONNAGE.md` (~700 lignes) : rationale complète (naturalité, couverture, tableau phonème→occurrences→n° de phrases, contrastes, compatibilité MFA, dimensionnement, split éval, besoins complémentaires) ;
  - `corpus/etalonnage.txt` : **384 phrases, une par ligne, format lisible MFA/Whisper**.
- **Conception** : 100 % phrases naturelles parlables (listes interdites, choix 13/11) ; **20 blocs thématiques** ; **bloc de contrastes quasi-minimaux en contexte** (n° 215-235 : b/p, d/t, g/k, v/f, z/s, ʃ/s, ʃ/ʒ, triple nasale, e/ɛ, o/ɔ, u/y, a/ɑ, œ/ø, ɥ, l/r) ; nasales très denses (`ɑ̃` 329, `ɔ̃` 196, `ɛ̃` 117, `œ̃` 63 — distorsion majeure de la dysarthrie) ; phrases courtes « fatigue » (3-13 mots, médiane 8) ; **les 12 phrases studio `corpus_*` existantes réutilisées telles quelles** (n° 34-45) pour rester cohérent avec le manifest.
- **Couverture** (G2P automatisé, indicatif ±10 %) : **les 35 unités phonémiques du FR présentes**, toutes ≥ 50 occurrences sauf `ɑ` (8, allophone de `a`, justifié) ; `ɲ` 50, `ɥ` 65, `w` 92, `ø` 52, `œ` 69, `ə` 540, `ʃ` 115, `ʒ` 144. Vocabulaire : 3 092 mots / 1 175 formes uniques, ~92 % en haut de fréquence Lexique383 → la voix standard n'est pas « tirée » vers un lexique exotique.
- **Dimensionnement** : **≈ 19,3 min @160 mots/min, ≈ 21,3 min @145** (lecteur fatigable) → **cible ~20 min de lecture tenue**, compatible avec le budget manuel « adaptation ≤ 1 h/1 h 30 » (§8). Split éval proposé : phrases n° multiples de 10 (38 phrases, 10 %).
- **Points d'attention pour la suite** : (1) comptage phonémique indicatif — **vérité terrain = dictionnaire MFA**, lancer `mfa validate-dictionary` avant l'alignement ; (2) OOV possibles à préparer en IPA : *Zoé* `/zɔe/`, *Lyon* `/ljɔ̃/` + mots composés à vérifier ; (3) `œ̃/ɛ̃` fusionne à l'oral chez beaucoup de locuteurs (notés séparément pour MFA) ; (4) besoins complémentaires listés §7 du doc mais non produits : vocabulaire personnel, chiffres/symboles oraux, commandes vocales, NATO, prosodie/ponctuation, lexique applicatif ; (5) aucun anglais, aucun doublon (vérifié).
- **Prochaine étape inchangée** : MFA local (installation + dictionnaire FR + `validate-dictionary` sur ce corpus) → script d'entraînement LoRA réel.

### 10. MFA local installé + dictionnaire/acoustique/G2P `french_mfa` + OOV du corpus — 16/11
- **Échec initial (pip)** : `montreal-forced-aligner` installé via pip/uv (`venv-mfa`) **ne fonctionne pas** — le paquet PyPI n'inclut ni ne déclare `kalpy` (bindings pybind11 de Kaldi, le cœur de calcul de MFA 3.x) ; `ModuleNotFoundError: No module named '_kalpy'` à chaque commande. kalpy n'existe pas sur PyPI (que `kalpy-kaldi`, qui exige une compilation de Kaldi → `KALDI_ROOT`) ; la voie officielle est **conda-forge**.
- **Installation réussie via micromamba (Conda léger, isolé)** : `micromamba.exe` + environnement **`%TEMP%\opencode\mfa-conda`** (Python 3.13, `montreal-forced-aligner 3.4.3`, `kalpy 0.10.5`, `kaldi 5.5.1172`, pynini…) depuis conda-forge ; **`mfa version` = 3.4.3, exit 0**. `.venv` et `venv-rocm` jamais touchés. (Ancien `venv-mfa` pip = abandonné.)
- **3 pièges Windows résolus** (à retenir pour le packaging public) : (1) **`MAX_PATH` = 260 caractères** — le fichier `.../scikit-learn/.../__pycache__/test_monotonic_constraints.cpython-313.pyc` dépassait de 262 → extraction ratée, `remove_all: Le répertoire n'est pas vide` en boucle → **cache déplacé vers `%TEMP%\mfa-root`** (chemin final 249 caractères) ; (2) verrous de fichiers (attributs lecture seule) sur le cache → `attrib -r -s -h` + `rmdir` ; (3) **`libsndfile.dll` invisible sans activation Conda** → PREFIXER le PATH (`<prefix>\Library\bin` + `<prefix>\Scripts`) avant chaque appel `mfa`.
- **Modèles téléchargés** : `mfa model download dictionary french_mfa` + `acoustic french_mfa` + `g2p french_mfa` (exit 0) → `Documents\MFA\pretrained_models\` (`french_mfa.dict` 4,6 Mo, 105 731 entrées).
- **OOV du corpus** (script maison contre `french_mfa.dict`) : **21 mots uniques sur 2 965 tokens seulement** (0,7 %) — *Zoé* et *Lyon*, annoncés possibles, sont en fait **dans le dictionnaire**. Les 21 : citron(×2), achetons, aiguisé, mijote, coassent, bondé, klaxonnant, fêtons, quoiqu'il, fournée, croustillantes, filante, rafraîchit, vibre, broutent, ondule, sauvage, scanne, enseignons, ramassons, termines — surtout des formes verbales inflectées rares pour MFA.
- **G2P terminé (16/11)** : 1re tentative **échouée** — passer un *fichier* à `mfa g2p` active le mode « liste de mots » et **ignore `--dictionary_path`** (le filtre OOV n'existe que pour une entrée en *dossier*) → MFA a traité les phrases entières comme des « mots », planté au 1er élément (`min() iterable argument is empty` dans `generator.py:695` — aucune prononciation pour une phrase) et laissé **3 workers G2P orphelins en boucle** (CPU 100 %, à tuer manuellement). **Correction** : `corpus/oov_words.txt` (21 mots, un par ligne) → `mfa g2p corpus/oov_words.txt french_mfa corpus/oov_extra.dict --num_pronunciations 1` = **21/21 en 8,9 s, exit 0**. Prononciations IPA validées (ex. `citron → s i t ʁ ɔ̃`, `rafraîchit → ʁ a f ʁ ɛ ʃ i`, `klaxonnant → k l a k s ɔ n ɑ̃`).
- **Dictionnaire étendu construit** : `corpus/french_mfa_ext.dict` = `french_mfa.dict` (107 172 lignes — format `mot <4 probas optionnelles> phonèmes`, plusieurs prononciations par mot) + `oov_extra.dict` (21) = **107 193 lignes, sans BOM** ; regénérable en une commande (artefact dérivé, non commité, à mettre en .gitignore). Le parseur MFA (`utils.py::parse_dictionary_file`) traite les colonnes numériques comme **optionnelles** → nos lignes G2P au format `mot\tphonèmes` (natif d'export G2P) sont acceptées telles quelles.
- **Prochaine étape** : `mfa validate` sur le corpus (dès que l'audio de lecture existera) → script d'entraînement LoRA réel.
- **Exigence livraison (demande utilisateur 16/11)** : la version publique doit offrir **le même degré d'adaptation** ; **tout embarquer dans l'installateur pas obligatoire** - téléchargement au **premier démarrage** acceptable, mais **l'aide/manuel doit décrire le rôle de chaque téléchargement et prévenir de ce que l'installateur est en train de faire** (quoi/quoi/pourquoi/durée) ; aucune installation externe (Conda/pip) demandée à l'utilisateur. Inscrit au CAHIER_DES_CHARGES Module 3 + PROMPT_REPRISE §4.

### 11. Script d'entraînement LoRA réel `tools/lora_train.py` + smoke test OK — 16/11
- **Écrit** : manifeste JSONL en entrée (`{"audio": ..., "text": ...}`) → `soundfile` + `soxr` (16 kHz, mono, troncature `--max-frames`…) → `WhisperFeatureExtractor(padding=False)` mel **variable-length** (patch du banc) → labels `tokenizer(text)` → **collate padding par batch** (jamais à 3000 trames) → AdamW lr 1e-4, clip norm 1.0, autocast bf16 sur poids gelés + adaptateurs q/v r=16 fp32 → logs `training_log.jsonl` + `run_config.json` → `save_pretrained` (adaptateur PEFT). Réutilise à l'identique le **shim PEFT 0.21 ↔ transformers 5.23** et le **patch variable-length** du banc.
- **Terminologie** (question utilisateur 16/11) : « epoch » traduit « époque » = **calque fautif** — en français on dit **« passage »** (un passage = un tour complet sur tous les segments du corpus ; 3 passages = le modèle voit chaque phrase 3 fois). Tous les affichages/flags du script corrigés (`--passages`, logs).
- **Smoke test OK (exit 0)** : mini-manifeste synthétique 6 WAV 16 kHz (3-7 s, `%TEMP%\opencode\smoke_lora`) → `--passages 1 --steps 3 --batch 2 --max-frames 600` → **perte 7,41 → 6,96**, 0,7-1,7 s/pas, adaptateur **13,1 Mo** + `run_config.json` + log JSONL sauvegardés. Labels vérifiés : **SOT `50258` en tête, EOT `50257` en fin** (format seq2seq correct). Avertissement `float(loss)` corrigé (`loss.detach()`).
- **Dépendances ajoutées à `venv-rocm`** : `soundfile 0.14.0` + `soxr 1.1.0` (ni scipy ni librosa — feature extractor Whisper pur torch). Avertissements MIOpen gfx1010 (CK grouped conv absent) = **inoffensifs**, le kernel HIP reste utilisé.
- **Débit mesuré sur ce smoke** : ~4 878 seg/h (batch 2, 600 trames) — le batch 8/500 trames du banc reste la config visée (~13 000 seg/h).
- **Prochaine étape** : `mfa validate` (dès audio de lecture) → alignement MFA → **manifeste réel** (384 phrases) → entraînement complet → fusion LoRA + ré-export ONNX.

### 12. Studio enrichi (434 prompts, 384 phrases corpus) + 3 exigences de réutilisation — 16/11
- **Studio enrichi (`cc11f80`)** : `calibration_studio.py` charge désormais `corpus/etalonnage.txt` au démarrage → **384 prompts `utt0001`..`utt0384`** (mappés sur `etalonnage_mfa.txt` pour le jumelage WAV MFA) en plus des 50 existants = **434 prompts** ; si le fichier est absent (installation publique), seuls les 50 intégrés restent. Test mis à jour : **6/6 OK**. Studio **lancé** pour l'enregistrement (démarrage = premier manquant = `nato_alpha` ; 26 OTAN + 12 `corpus_*` restent avant les 384 utt).
- **3 exigences utilisateur (16/11), consignées CAHIER Module 3 + PROMPT_REPRISE §4** : **(1)** relancer le **Studio depuis l'application principale** à volonté (refaire/compléter tout le corpus) ; **(2)** depuis « Corriger ça », après adaptation du texte, **enregistrer aussitôt l'audio de la reformulation** (Studio en mode « correction → prompt ») ; **(3)** bouton **« Écouter le segment »** dans l'interface de correction pour décider si corriger ou jeter — **l'audio existe déjà** (`ShadowSegment.audio_pcm`, 25 derniers souffles dans `shadow_buffer`) : pas de nouveau collecteur, juste un bouton de lecture + accès à la `CorrectionWindow`.
- **Suite immédiate** : enregistrement du corpus par l'utilisateur (20 min) → `mfa validate` + alignement → manifeste réel → entraînement complet.

### 13. Studio : arrêt automatique VAD + accès depuis l'app ; diagnostic/réparation F8-F9 — 17/11
- **Arrêt automatique du segment (fini le clic « Arrêter »)** : `BreathSegmenter` (VAD Silero existant, `silence_pause_ms=800`, `min_speech_ms=224`, `max_segment_s=60`) branché dans le callback audio du Studio ; le flag posé dans le thread audio est consommé par `_update_meter` (thread GUI) → `_stop_recording()` (méthode extraite de `_toggle_recording`). Le bouton affiche « 🎙️ Parlez… l'arrêt est AUTOMATIQUE après la fin de votre phrase ». **Aucune hésitation attendue en studio** : l'utilisateur jette les segments dégradés (🔄) plutôt que de chercher le point d'arrêt.
- **Enchaînement automatique (déjà en place `1330eff`)** : 500 ms après ✅ Valider ou 🔄, l'enregistrement suivant démarre seul. Seul clic restant : ✅ ou 🔄 par segment.
- **Accès au Studio depuis l'application (exigence « vraiment besoin » 16/11)** : bouton **[🎙️ Studio]** du HUD + commande vocale **« Ouvrir le studio »** (intent `OPEN_STUDIO`, 6 formes testées, bloqué en mode épellation) → `open_calibration_studio()` : fenêtre unique réutilisée, reprise au premier prompt manquant, **dictée mise en veille** (`toggle_sleep("studio")`) pour ne pas faire deux flux micro sur le même device, **réveil automatique à la fermeture** (`closeEvent` → `on_close` → `_on_studio_closed`). La commande vocale (thread STT) passe par le signal `HUDSignals.studio_requested` (ouvrir une fenêtre depuis le thread STT n'est pas sûr) ; le clic bouton appelle le callback directement. Bug attrapé au lancement : `NameError: on_open_studio` dans `_build_ui` (paramètre `__init__` au lieu de `self.`) — corrigé.
- **Diagnostic F8/F9 « ça ne fonctionne pas » (hypothèse focus de l'utilisateur — FAUSSE)** : `pynput` est un **hook global Windows** (`SetWindowsHookEx`), le focus n'entre pas en jeu — confirmé en live : F8/F9 injectés depuis un autre processus alors que « Program Manager » est au premier plan → reçus. **Cause réelle : le listener clavier de l'app était muet** alors que le listener souris du même `GlobalInputMonitor` fonctionnait (`cursor_context_cleared` encore journalisés). Le hook isolé (même pynput, même config) voyait les touches → problème dans l'app, pas dans pynput/Dragon (F8 ne fait rien sur Dragon, vérifié).
- **Réparation (`e117040`)** : (1) `_on_key_press` enveloppé dans try/except — **une exception non interceptée dans un callback pynput tue silencieusement le thread du listener = plus aucun raccourci**, avec journal `hotkey_error` ; (2) trace `hotkey_seen` pour F8/F9 (preuve de réception) branchée sur `injection_logger` via `on_debug` ; (3) **le moniteur démarre désormais AVANT le chargement du moteur** (avant : F8/F9 inertes pendant plusieurs secondes de chargement, et muets si le chargement échouait) — `toggle_mute`/`toggle_sleep` ignorent proprement (`engine_not_ready`) tant que le moteur n'est pas prêt.
- **Preuve live** : `hotkey_seen` → `mic_state_changed` (F8 ×2) et `hotkey_seen` → `sleep_state_changed` (F9) dans la foulée, quel que soit le focus. **Tests ajoutés (`tests/test_hotkeys.py`, 4 tests)** : dispatch F8/F9, survie du callback à une exception (+ journal), touches inconnues ignorées, pas de journal si `on_debug=None`.
- **Suite complète : 151 passed, 3 deselected** (143 avant + 4 studio/commandes déjà verts + 4 hotkeys). Commit + push `e117040`.
- **Note venv (question utilisateur 17/11)** : l'utilisateur veut à terme tout installer sur son Python système (production) et supprimer le venv — **conservé pour l'instant** (filet de dev, rien à voir avec la livraison) ; « sortir du venv » = sujet du packaging production (installateur + téléchargement au 1er démarrage, §10).
- **Retour utilisateur 17/11 (exigence 4, CAHIER Module 3 + PROMPT §4bis)** : l'enregistrement prompt par prompt est **« extrêmement long »** (retour à 70/434 en cours de session) — **pour le futur du produit**, prévoir un mode **« lecture longue »** (bloc de phrases lu d'une traite, 1 clic par bloc, découpage VAD + segments/manifeste produits par l'alignement MFA, rejet individuel du seul segment fautif) ou la **dictée naturelle continue** (l'utilisateur lit le corpus dans son éditeur, l'app capture les segments — zéro clic). Rien ne change au Studio tant que l'utilisateur enregistre (choix explicite « ne change rien pour moi »).
- **Suite immédiate** : **enregistrement du corpus EN COURS par l'utilisateur** (Studio lancé 17/11, auto-stop VAD + enchaînement actifs ; retour à 70/434) → `mfa validate` + alignement → manifeste → entraînement complet.

### 14. Mode « Lecture guidée » zéro clic dans le Studio (`f70cfcc`) — 17/11
- **Retour utilisateur** : l'enregistrement prompt par prompt est « extrêmement long » (70/434) ; demande de trouver autre chose, en conservant la capacité de dire « j'ai fourché ». Référence : **wizard d'entraînement Windows Speech Recognition / SAPI** (lecture continue, avancement automatique, pause si incompris) — étudié le 17/11 — mais **sans sa dérive** (Windows garde tout et fait la moyenne après 2 essais ratés = profil pollué).
- **Décision (question 17/11, validée par l'utilisateur)** : appliquer le principe au Studio actuel **sans toucher aux 78 segments déjà enregistrés** (manifeste conservé à l'identique, testé).
- **Fonctionnement (bouton 🚀 « Lecture guidée : ON » par défaut, OFF = validation manuelle ✅/🔄 d'avant)** :
  1. **Avancement sans clic** : fin de phrase détectée par VAD (déjà en place) → transcription STT → **similarité texte** (Levenshtein normalisé, accents/ponctuation/apostrophes ignorés) :
     - **≥ 70 %** → ✅ validation automatique + phrase suivante **seule** ;
     - **45-70 %** → conservé mais marqué **`review`** (⚠️ file de révision, **une seule passe** — anti-boucle `_visited_reviews`) ;
     - **< 45 %** → **audio abandonné** (jamais de moyenne) + **même phrase relue** automatiquement ; **3 essais max** puis dernier essai conservé + marqué `review` ;
  2. **Commande vocale « J'ai fourché »** (ou « Oups », détection fuzzy sur la transcription) :
     - dite **pendant la phrase suivante** (décalage naturel) → **rejette la dernière phrase validée** (`_last_validated_index`), son entrée est retirée du manifeste et elle redevient la phrase à relire ;
     - dite **pendant la lecture de la phrase** (ou phrase lue + commande dans le même segment) → rejet du **segment en cours** ;
  3. **Bouton ⚠️ Réviser (N)** en en-tête : écoute l'audio existant (chargé depuis le WAV) → ✅ garder ou 🔄 refaire ; une seule passe (le flag `review` reste dans le manifeste pour information) ;
  4. **Navigation guidée** : saute les prompts déjà enregistrés, enchaîne les non-enregistrés puis la file de révision, ferme à la fin.
- **Points d'implémentation** : fonctions pures `text_similarity()` / `is_stutter_command()` / `_normalize_for_match()` (module-level, testables) ; `_guided_decide()` prend la décision dans `_stop_recording` (mode guidé) ; navigation `auto=True` préserve la référence « dernier validé » même en cas de saut d'index (les clics ⬅️/⏭ manuels la réinitialisent) ; sans moteur STT chargé → repli sur la validation manuelle (message « moteur pas encore chargé »).
- **Tests : +7 → 158 passed, 3 deselected** (similarité/accents, détection commande, auto-validation sans clic, échec → reprise du même prompt, 3 essais → révision, « j'ai fourché » → rejet du validé, **conservation du manifeste existant**).
- **Suite immédiate** : relancer le Studio pour l'utilisateur (🚀 ON par défaut, un seul clic ▶ au début) → fin d'enregistrement → `mfa validate` + alignement → manifeste → entraînement complet.

### 15. Entraînement LoRA complet OK + surveillance thermique ADL + fusion/export ONNX finetuné branché dans l'app — 18/11
- **Entraînement complet TERMINÉ avec succès (18/11, feu vert utilisateur obtenu la veille)** : `adapters/lora_full` (`adapter_model.safetensors` 12,5 Mo + `adapter_config.json` + `run_config.json` + `training_log.jsonl`) — **540 pas / 10 passages / batch 8**, perte **3,0454 → 0,0032**, 1681 s hors pauses (2,52 s/pas, ~11 422 seg/h) → `RESULTAT: OK`, `TRAIN_EXIT=0`. LoRA q/v r=16 (0,40 %) sur `openai/whisper-large-v3-turbo`.
- **Surveillance thermique écrite + validée en conditions réelles (30 pauses)** : `tools/thermal_guard.py` (`AdlGpuMonitor` via API ADL `atiadlxx.dll` — `ADL2_New_QueryPMLogData_Get`, capteurs EDGE=8/HOTSPOT=27/ACTIVITY=19/POWER=23 — + `CpuMonitor` + `ThermalGuard`) intégré à `tools/lora_train.py` (args `--max-temp/--resume-temp/--max-cpu-temp/--resume-cpu-temp/--thermal-every/--no-thermal`). **Pause GPU 80 °C / reprise 70 °C** ; pause = **arrêt en cours de route dans la RAM** (pas de checkpoint/reprise, choix utilisateur « solution 1 ») ; événement `thermal_pause` journalisé, pauses déduites du temps actif (champs `active_sec`/`thermal_pauses`/`thermal_pause_sec` dans `run_config.json`) — **30 pauses / 320 s** sur la session. Capteur CPU **introuvable sur la machine** (3 voies testées) → ignoré silencieusement (règle « capteur absent = ignoré »). Tests logique de pause (fake) + `py_compile` + `--help` OK.
- **Choix outillage export** : `optimum` absent partout ; `optimum-onnx` exige `transformers<4.58` (venv-rocm = 5.23) → **venv dédié `%TEMP%\opencode\venv-onnx`** (torch 2.15 CPU + transformers 4.57.6 + peft 0.21.3 + optimum 2.x + onnxconverter-common).
- **`tools/export_onnx.py` (nouveau, pipeline complet)** : (1) fusion `merge_and_unload` base + adapter → checkpoint HF ; (2) export ONNX via `optimum.main_export` **`task="automatic-speech-recognition-with-past"`** (sans `-with-past`, `decoder_with_past` n'est PAS exporté) en **fp32 d'abord** — le kwarg `dtype="fp16"` d'optimum 2.x ne convertit que les entrées dummy et produit un graphe mixte `LayerNormalization` refusé par ORT ; (3) conversion fp16 maison (`convert_float_to_float16(keep_io_types=True)`) : **poids internes f16 + IO graph f32, comme la référence onnx-community** ; (4) suppression de `decoder_model_merged` (jamais utilisée par l'app) ; (5) renommage convention `*_fp16.onnx` ; (6) patch dynamique encodeur.
- **3 pièges de conversion fp16 diagnostiqués + corrigés (intégrés dans `_repair_keep_io_artifacts`)** : **(a)** l'encodeur fp32 pèse ~2,4 Go → `infer_shapes` (serialisation protobuf) échoue au-delà de 2 Go → inférence **sans les données externes** puis rechargement dans le proto ; `convert_float_to_float16_model_path` échoue aussi (`NamedTemporaryFile` verrouillé sous Windows) ; **(b)** casts `to=f32` devenus obsolètes (value_info devenues f16, attribut non suivi) → conflit de type ORT ; **(c)** consommateurs internes d'une sortie de graphe laissés sur la tenseur f32 du cast → `MatMul` f16/f32 → rebranchement sur l'entrée f16 du cast ; puis purge + ré-inférence des value_info.
- **Patch encodeur dynamique EXTRAIT en module partagé** : `src/phenix_voice/stt/onnx_dynamic_encoder.py` (`make_encoder_dynamic`/`build_dynamic_encoder_file`) — repris de `engine.py` mais **générique : cibles trouvées par structure** (consommateur de `embed_positions.weight`, constantes Reshape 1D `[-1,1500,...]` → `[0,-1,...]`, découpe `Slice` dynamique des positions) plutôt que par nom de nœud → valide pour le graphe onnx-community **et** pour un export optimum. **Validation : delta max 0.00000** vs patch historique sur 1200 et 3000 trames (même mel, DML). Bug corrigé au passage : constantes Reshape **1D** (`arr.ndim == 1`, pas `>= 2`).
- **`engine.py` branché sur le finetuné** : nouvel arg `finetuned_dir=Path("models/finetuned")` + `_resolve_model_paths()` — les 3 graphes sont pris **en priorité s'ils sont complets**, sinon repli cache HF onnx-community ; encodeur dynamique partagé (suppression du patch codé en dur dans `build_or_get_dynamic_encoder`).
- **Test de transcription comparatif (base vs LoRA, wav réels)** : `cmd_corriger_ca` → base « Corriger ça, » / LoRA « Corriger ça » ; `corpus_01` identique ; `corpus_02` → **« sœur » avec œ** (LoRA plus correct que la base) ; inférence 0,29-0,30 s (pas de régression).
- **Suite complète : 158 passed, 3 deselected** (rien de cassé). Artefacts MFA régénérables ajoutés au `.gitignore` (`corpus/mfa_in/`, `corpus/mfa_aligned/`).
- **Suite immédiate** : commit + push ; l'app/Studio n'ayant pas tourné pendant l'export, **validation terrain à froid** (démarrage app → dictée réelle) avant de considérer l'étape 5 comme close.

### 16. Bug « mute vocal puis F8 ne rallume pas le micro » — cause racine trouvée et corrigée (19/11)
- **Symptôme** : « Couper Phénix » coupe bien le micro, mais F8 ne le rallume plus (et F9 était concerné à l'identique). Le journal montrait `hotkey_seen` bien reçu mais **zéro** `mic_state_changed` en `source=hotkey` (137 entrées en `source=ui` seulement) + une exception `stt_worker_loop` le 19:36:23.
- **Cause racine (3 défauts enchaînés, prouvés par le journal + un test Python isolé)** :
  1. **`hotkeys.py` appelle `on_toggle_mute(source="hotkey", key="F8")`** mais le paramètre de `toggle_mute` s'appelle `source_or_checked` → le `source="hotkey"` atterrit dans `**details` → `log_action(..., source=source, **details)` reçoit `source` **en double** → `TypeError: got multiple values for keyword argument 'source'` (reproductible hors app).
  2. Ce `TypeError` survient **après** la bascule (`is_muted` déjà inversé), et le **repli `except TypeError: on_toggle_mute()`** de `hotkeys.py` rappelait le callback **sans argument** → **seconde bascule qui annulait la première** → F8 ne changeait jamais l'état. Le seul `mic_state_changed` journalisé venait du repli (`source=ui`) — d'où l'absence totale de `source=hotkey`.
  3. **`mute_mic_completely` envoyait `action="mute_completely"`** alors que `log_action(action, ...)` reçoit déjà `action` en positionnel → `TypeError` (l'exception du 19:36:23) : le mute s'appliquait (états posés avant le log) mais le tour de boucle STT était tué et `command_executed` jamais journalisé.
- **Corrections** :
  - `main.py::toggle_mute` / `toggle_sleep` : `details.pop("source", source_or_checked)` — le `source` venant de `hotkeys.py` est désormais absorbé **et journalisé correctement** (`source=hotkey` au lieu de `ui`) ;
  - `main.py::mute_mic_completely` : kwarg en collision renommé `action=` → `via="voice_command"` ;
  - `hotkeys.py` : **suppression des replis `except TypeError`** (mute/sleep/nav/souris) — ils étaient la cause de la double bascule ; tous les callbacks acceptent `**details`, et `_on_key_press` journalise déjà toute exception (`hotkey_error`) sans tuer le listener.
- **Tests : +3 → `tests/test_hotkeys.py` = 7 tests** : (1) un callback qui plante en `TypeError` n'est appelé **qu'une fois** (régression directe), (2) `toggle_mute`/`toggle_sleep` avec `source="hotkey"` basculent **une seule fois** et journalisent `source=hotkey`, (3) `mute_mic_completely` ne lève plus d'exception et journalise `via=voice_command`.
- **Validation** : `test_hotkeys.py` + `test_command_matching.py` = **25 passed** ; suite complète = **163 passed, 1 failed** — l'échec `test_phase1.py::test_user_voice_calibration_samples_if_present` **reproduit sur l'arbre propre (stash)** = régression **préexistante** (échantillons `cmd_oups`), sans rapport avec ce fix.
- **Suite immédiate** : commit + push, validation terrain (mute vocal « Couper Phénix » → F8 doit rallumer), puis reprendre les **2 fixes DTW validés** (garde-fou « commande valide » + seuil 0,11).

### 17. Fix F8 validé au terrain + garde-fou DTW « Virgule » → « Au repos » (19/11)
- **Fix F8 validé par l'utilisateur en conditions réelles** (« j'ai fait le test manuellement, ça fonctionne ») → commit `16bf23c` close la boucle du §16.
- **Reste : « , » rend toujours « Au repos »** → les 2 fixes DTW validés ont été implémentés (commit `a41117f`) :
  1. **Garde-fou « commande valide »** : `is_phenix_command(text)` dans `postprocess/punctuation.py` (union de tous les index `*_KEYS` + `command_keys()`), appelé par le court-circuit `acoustic_fp_match` de `plausibility.arbitrate` — un template qui n'est pas une commande Phénix reconnue est **ignoré** (le texte du STT est préservé). Vérifié : « Au repos » → KO, « Écoute » → KO, toutes les vraies commandes (`Couper Phénix`, `Phénix repos`, `Choisir un`…) → OK.
  2. **Seuil DTW 0,16 → 0,11** (`audio/fingerprints.py`) : vrais matches OTAN ≈ 0,107 acceptés, faux positifs (≥ 0,136) rejetés.
- **Vérification directe** : `arbitrate(raw='Virgule', fp=('Au repos', 0.14))` → best_text `'Virgule'`, `was_adapted=False` ; `fp=('Couper Phénix', 0.1)` → reste prioritaire.
- **Tests** : +1 `test_arbitrator_rejects_dtw_template_that_is_not_a_phenix_command` → ciblé 9 passed ; suite complète **163 passed + 1 nouveau = 164**, 1 échec préexistant `test_phase1` (cmd_oups, hors sujet, déjà constaté sur arbre propre).
- **Note** : la suppression du wav `cmd_au_repos` au studio n'est **plus nécessaire** (le garde-fou le rend inerte), mais reste possible pour alléger le manifeste.
- **Suite immédiate** : **discussion de l'ouverture au développement communautaire** (messages forums, revue de code, lignes mortes/optimisations) — consigne utilisateur : en parler AVANT tout travail de préparation.

### 18. Ouverture au développement communautaire — préparatifs (19/11)
- **Démarche discutée avec l'utilisateur (outil `question`) puis validée** :
  1. **Mode** : appel à contributeurs (dépôt ouvert + issues « bonne première contribution » + messages forums pour recruter 2-3 co-développeurs ; l'auteur garde la main sur le merge).
  2. **Canaux** : forums francophones + Tech for Good (FR), Reddit/HN en option (EN).
  3. **Ordre** : audience d'abord (LICENSE/CONTRIBUTING/README → audit code → issues → messages).
  4. **Licence** : **GNU GPLv3** (`LICENSE` officiel téléchargé, `pyproject.toml` MIT → `GPL-3.0-only`).
  5. **Transparence exigée par l'utilisateur dans TOUS les messages** : développement **100 % IA** de sa part (il ne code pas en Python aujourd'hui), projet estimé à **moins de 25 % terminé**, appel explicite à des collaborateurs pour **auditer/architecturer**. *Révisé 20/11* : préciser qu'il **a été formé au développement il y a une dizaine d'années** et a donc **supervisé** le projet (cadrage, architecture, validation terrain) — pour éviter la question « pourquoi un projet aussi gros tout seul ».
- **Fait (commits `f20d21f` puis `38bb6df`, dépôt passé PUBLIC via `gh repo edit`)** :
  - `LICENSE` (GPL-3.0) + `CONTRIBUTING.md` (mise en place `.venv`, ~160 tests, conventions : commits ASCII, code en français, zéro réseau, note Lexique 383 = CC BY-SA 4.0) ;
  - README : statut, avertissement transparence IA, phases 1-5 marquées terminées (roadmap avant périmée), sections Licence/Contribuer ;
  - `docs/APPEL_CONTRIBUTEURS.md` : 4 messages prêts (Tech for Good FR, Reddit r/opensource EN, forum FR technique, message court) + checklist de publication.
- **Audit de confidentialité** : aucun `user_data/`, `logs/`, `.wav` ni manifeste d'étalonnage dans l'historique git ✅ ; **prénom anonymisé** (« laure » → « camille » fictif) dans `main.py`, `symbols.py`, `test_symbols.py`, les outils `build_mfa_corpus.py`/`textgrid_to_manifest.py` et le JOURNAL (chemin `C:\Users\...`). Tests vérifiés après remplacement (**35 passed** sur `test_symbols` + `test_command_matching`).
- **Extension OpenCode Browse** : la notification d'installation suggérée par OpenCode a été identifiée (extension Chrome officielle permettant à l'agent d'utiliser le vrai navigateur avec les sessions de l'utilisateur) — utile pour publier les messages forums automatiquement ; à installer depuis le Chrome Web Store si l'utilisateur le souhaite.
- **Audit du code** : sous-agent d'audit (code mort, doublons, optimisations, dette technique) → rapport rendu, issues créées (voir Suite).
- **Reste** : ~~créer les issues à partir de l'audit~~ **fait (18/18, voir Suite)**.
- **Suite (19/11, même session)** :
  - **Sous-agent d'audit rendu** : scan AST des 51 fichiers `.py` (~11 500 lignes) croisé aux usages réels → rapport en 4 sections (code mort, doublons, optimisations, dette technique), 0 marqueur TODO/FIXME dans le code, top 5 des issues les plus recruteuses. Points saillants : `DirectTextInjector` mort, snapshots jamais restaurables (protection anti-dérive inefficace), 3 implémentations de normalisation, `ShadowBuffer` sans verrou (2 threads), I/O disque synchrone dans la boucle STT, `main.py` = 1408 lignes / une classe de 1242, 0 CI.
  - **Extension OpenCode Browse installée et appairée** (`irm .../install.ps1 | iex` → browse 0.1.5, Brave connecté, relais local :19988) : permet désormais d'ouvrir/piloter les onglets Brave (sessions forums déjà connectées) pour publier les messages à la place de l'utilisateur.
  - **18 issues GitHub créées** (script `%TEMP%\opencode\create_issues.ps1`, 18/18 OK) : #1 chaîne qualité (CI+ruff+templates), #2 nettoyage code mort one-shot, #3 `DirectTextInjector`, #4 restauration snapshots, #5 `learn_word_mapping` figé, #6 champs/paquets morts, #7 triple normalisation, #8 transitions micro/veille dupliquées, #9 boilerplate routage, #10 double journal JSONL, #11 writer log asynchrone, #12 `create_snapshot` asynchrone, #13 verrou `ShadowBuffer`, #14 vectorisation DTW, #15 tests manquants (capture/injector/snapshot), #16 `except Exception` silencieux, #17 doc vs réalité (+ `uiautomation` mort), #18 découpage `PhenixVoiceController`.
- **Reste** : publier les messages `docs/APPEL_CONTRIBUTEURS.md` (via Browse ou manuellement) → puis reprendre la roadmap (étape 2, « Corriger ça », étapes 3-4).

### 19. Sujet Developpez publié, retours intégrés, issues #19-#21 (29/11)
- **L'utilisateur a publié le sujet** sur developpez.net (`d2186822`, 20/11, pseudo **Flyjet**) avec le message promotionnel. **5 messages** relus via Browse.
- **Retour gabi7756** (critique utile) : « infaillible » abusif (aucune détection n'est fiable à 100 %), liste des troubles non exhaustive (bégaiement variable = difficile), pas de specs minimales/benchmark, **god-méthode** (= classe dieu → notre `PhenixVoiceController` de 1242 lignes = **issue #18**), **logs en clair jamais purgés**, remarque sarcastique sur l'envoi de mail depuis OpenCode.
- **Réponse de l'utilisateur** (dictée avec l'app) : a reconnu les défauts, corrigé « infaillible » en « protection contre la dérive » (exactement ce que fait le DTW), assumé 8 Go VRAM = seule machine testée.
- **2ᵉ répondant (pseudo mathieu, sous Linux)** : propose une aide concrète. L'utilisateur a **repris le développement** grâce à cette proposition, puis a détecté **2 faussetés dans son propre message 5** : (a) « rien de spécifique à Windows » = **faux** (`os_control/` = Win32 `SendInput`/`GetForegroundWindow` + `onnxruntime-directml` n'a que des wheels Windows → `pip install` échoue sur Linux), (b) « télécharger le modèle Whisper suffit » = faux aussi.
- **Message de correction rédigé (par l'agent, relu et validé par l'utilisateur — aucune trace de l'aide dans le texte publié)** : corrections des 2 faussetés + réponse sérieuse au point god-méthode + paragraphe @mathieu listant les issues faisables depuis Linux. Reformulations demandées : « redonné le goût » (pas « le coup »), « wheels » → « technologie disponible uniquement sous Windows », « ce n'est pas une vanne » → « **je le prends au sérieux** », suppression des métaréférences, **ignorée volontairement** la remarque sarcastique (stratégie assumée : ne pas répondre à une critique qui n'offre pas d'aide).
- **3 nouvelles issues créées** (feedback → chantiers) :
  - **#19** `dette-technique` : cartographie portable vs Windows-specific + assouplissement packaging (`onnxruntime-directml` conditionnel `sys_platform == 'win32'`, repli `onnxruntime` CPU) → débloque mathieu ;
  - **#20** `optimisation` : purge/rotation + mode privé des journaux de dictée (données en clair illimitées) ;
  - **#21** `bonne-premiere-contribution` : configs minimales + benchmark reproductible (`tools/bench_hw.py`) + tableau honnête « teste / non teste ».
- **Fix doc poussé `810c37a`** : « infaillibles » → « protégées contre la dérive… filet acoustique, pas garantie absolue » (README + messages).
- **Note coût** : l'utilisateur a demandé de **limiter les appels d'outils** (jetons) — Browse est utile mais coûteux ; privilégier le travail en local, navigateur seulement si nécessaire.
- **Reste** : valider la publication du message de correction ; puis reprendre les issues (ordre choisi : doc + nouvelles issues d'abord, ensuite #18 ou #2).

### 24. Issue #23 « Qualité des suggestions de correction » + diagnostic logs (30/11)
- **Issue #24 solde FAITE** : au redit pendant une correction, `transcribe(beam_alternatives=True)` force 2 hypothèses complètes et `exclude_seen()` écarte celles déjà proposées (`_seen_alternatives`) — fini la même hypothèse répétée à l'identique. Événement `correction_retry` journalisé. 1 test (`tests/test_suggestion_metrics.py`), 30 verts. Les six points de l'issue #24 sont désormais traités.
- **Issue #26 FAITE** : `postprocess/lexical_filter.py` filtre **uniquement les alternatives** (jamais le texte injecté) avec le correcteur Grammalecte local (`is_valid`), exception du vocabulaire personnel (`SpokenFormStore`, `learned_rules.json`, acronymes techniques) ; branché après `format_alternatives` dans la boucle STT ; étiquette `[D]` pas encore ajoutée (report). Le bouton « 🔑 + Forme orale » existant alimente déjà le vocabulaire personnel. 3 tests + 1 test NoOp, 23 verts.
- **Issue #27 prototype FAIT** : `postprocess/commands.py` registre `verbe → CommandSpec` (corriger/sélectionner/copier) avec `match_command()` tolérant accents/casse et occurrence ; `VoiceIntentType.COMMAND` + `command_name` dans `ProcessedUtterance` ; table `_COMMAND_HANDLERS` dans `main.py` branchée sur la table `intent → handler` de #18. `select_target()` sélectionne via UIA ; `copy_selection()` passe par un signal Qt `copy_requested` pour le presse-papier dans le thread GUI. 3 tests registre + 1 routing, 49 verts. Ajouter un verbe = une entrée, sans toucher au STT ni à `punctuation.py`.
- **Issue #25 terminée** : « Corriger \<texte\> » fonctionne avec occurrences numérotées (`occurrence deux`, `numéro 3`) : `TargetReader.find/select/replace` (UIA, offsets de caractères), `ProcessedUtterance.occurrence`, routage vers `correct_target()` qui sélectionne la plage dans le document et ouvre la fenêtre de correction ; sur validation, `_perform_replacement` appelle `target_reader.replace()` (jamais le ShadowBuffer). 4 tests ciblés, 49 verts. Prototype : remplacement via `ValuePattern.SetValue` (texte brut, mise en forme riche non préservée — à améliorer plus tard).
- **Issue #27 créée** : registre de commandes paramétrées (`corriger/sélectionner/copier/…` sans enum fermée) opérant sur des **offsets de caractères dans le document cible** (UIA), pas sur les souffles — une sélection peut être à cheval sur plusieurs souffles ou sur du texte tapé.
- **Issue #26 créée** : filtrage des alternatives par dictionnaire français (correcteur Grammalecte local) avec exception du vocabulaire personnel, étiquette `[D]`, option « Ajouter au vocabulaire » ; le texte injecté par défaut reste inchangé.
- **Retours terrain 02/12 (12:56)** : (1) **réouverture intempestive** de la fenêtre de correction — causée par notre `_refresh_correction_after_apply` qui rouvrait même sans correctif ; `_refresh_correction_after_apply` vérifie d'abord les issues avec suggestions et ne rouvre que s'il en reste. (2) **espace après parenthèse ouvrante** : `adapt_chunk_to_context` l'ajoutait (`(` absent de la liste d'exclusion) ; ajout de `_OPENING_BRACKETS` à la condition `needs_space`. (3) **mot en double / effacement incorrect** : `replace_last_n` utilisait le compteur mémorisé, parfois faux d'un caractère ; il utilise désormais la longueur réellement injectée et journalise `backspace_count_mismatch`. 4 tests dédiés, 46 verts. (4) **mots inexistants écrits par Whisper** : noté pour une issue séparée (filtrage des alternatives par dictionnaire + mots personnels), non traité ici.
- **Issue #24 — saisie manuelle vs correctif grammatical** : choix utilisateur « appliquer puis recalculer ». `apply_manual_correction()` / `apply_pending_correction()` / `apply_grammar_replacement()` appellent désormais `_refresh_correction_after_apply()` (QTimer 0) qui réouvre « Corriger ça » sur le segment déjà corrigé : les suggestions grammaticales sont recalculées sur le texte corrigé, plus sur les anciens segments. La saisie manuelle n'est plus écrasée. 2 tests (`tests/test_grammar_adapter.py`), 20 verts.
- **Issue #25 — typographie contextuelle FAITE** : `adapt_typography_to_target()` ajuste **uniquement l'espace de liaison** d'après le caractère réel lu dans le document (parenthèse ouvrante après un mot → espace, virgule/point/fermante → jamais d'espace, `)` puis mot → espace, trait d'union de mot composé → collé, pas de double espace). Appelée dans le handler DICTATION avec le texte UIA **mis en cache** avant la transcription (une seule lecture par souffle). 4 tests (`tests/test_coherence.py`), 40 verts.
- **Issue #25 — contexte cible avant STT FAIT** : `build_contextual_prompt()` accepte `target_text` et ajoute « Texte cible : … » à l'`initial_prompt`, dans le même budget de 400 caractères que « Contexte récent » ; `_stt_worker_loop` appelle `self.target_reader.read()` **avant** `engine.transcribe()`. Désactivable avec `PHENIX_UIA=0`. Correctif au passage : `_clip_tail()` ne coupait pas correctement quand le texte tenait dans le budget. 2 tests (`tests/test_coherence.py`), 37 verts.
- **Issue #25 — prototype lecture seule FAIT** : `os_control/target_reader.py` avec `TargetTextReader`/`NoOpTargetReader`/`UIAReader` (lazy import `uiautomation`, `ValuePattern` puis `TextPattern`, extrait borné à 400 car., curseur `-1` en prototype) et fabrique désactivable (`PHENIX_UIA=0`). Appelé à l'ouverture de « Corriger ça », journalise `target_text_read` (fenêtre, longueur, curseur) **sans contenu**. 5 tests (`tests/test_target_reader.py`), 24 verts. Prochaine étape : injecter ce texte dans l'`initial_prompt` **avant** la transcription (comportement Dragon : « une » puis « pensée » écrit correctement du premier coup).
- **Issue #25 créée** : lecture du texte cible via UI Automation (typographie contextuelle d'après le caractère précédant le curseur + « Corriger \<texte\> » avec occurrences numérotées), prototype lecture seule d'abord, interface abstraite pour le portage ; issue #17 mise à jour pour ne pas supprimer la dépendance `uiautomation`.
- **Issue #24 — mode épellation CORRIGÉ** : les logs (18:54) montraient `Alpha` arbitré en `Effacer ça` par le filet DTW puis rejeté (`spelling_command_ignored`) — la lettre était perdue. La commande vocale « Mode épellation » elle est bien reconnue (09:49:32, 09:51:39, 09:55:43…) : ce n'était donc pas une mauvaise reconnaissance de commande, contrairement à l'hypothèse de l'utilisateur. `acoustic_match_for_mode()` désactive le filet de commandes pendant l'épellation ; 1 test, 18 verts.
- **Issue #24 — correction non appliquée CORRIGÉE À LA CAUSE** : à 09:50:25, `replace_last_inject` a ciblé « Phénix Voice — Correction » au lieu du document Notepad++ ; la correction partait dans le champ HUD, puis réapparaissait comme seul choix. Cause : `ctypes.WinDLL` sans `argtypes` tronquait le HWND 64 bits, et `SetForegroundWindow` échouait silencieusement. `os_control/win32_api.py` définit désormais les prototypes (HWND/BOOL/DWORD) et `focus_window()` avec `AttachThreadInput` pour contourner la restriction de vol de focus ; échec journalisé `focus_restore_failed`. 3 tests (`tests/test_correction_focus.py`), 19 verts.
- **Issue #24 — casse FAIT** : le souffle `FISQUE QUAND` (09:53:48, puis `PLUSQUE QUAND`/`PISQUE QUAND`) était injecté en majuscules : `adapt_chunk_to_context()` ne normalisait que la **première** lettre. Nouvelle fonction `_normalize_shouted_words()` : seuls les mots **entièrement** majuscules non acronymes (AMD, NVIDIA, OTAN, GPU, Phénix… sont préservés) repassent en minuscules avant replacement de la majuscule initiale. 2 tests (`tests/test_coherence.py`), 22 verts.
- **Issue #18 2e PR FAITE** : `PhenixVoiceController` passe de **931 à ~490 lignes** ; extraction de `services/correction.py` (356 l., 18 méthodes) et `services/mic_state.py` (110 l., 5 méthodes) sous forme de mixins sans état propre (comportement identique), et du handle Win32 dans `os_control/win32_api.py` (évite l'import circulaire). Imports morts nettoyés, monkeypatch des tests `'phenix_voice.main.sd/QTimer'` déplacé vers `services.correction`. Relecture des commentaires : **0 docstring manquante** sur les 5 fichiers touchés. Suite complète de jalon : **207 passed, 0 failed** ; ruff 0 erreur, 65/65 formatés.
- **Règle permanente ajoutée à `AGENTS.md` et `CONTRIBUTING.md`** : docstrings module/classe/fonction + commentaires en ligne sur seuils/Win32/signaux Qt/garde-fou anti-dérive, en français, sans sur-commenter l'évident.
- **Retour terrain 02/12 (second fichier)** : **« Couper Phénix » refusait de fonctionner** et l'utilisateur a dû fermer l'app à la main. Cause trouvée dans les logs : le STT entendait « Coupé Phénix » à confiance 0,88-0,90 → intention `dictation`, texte injecté. Le filet DTW était **court-circuité par la borne de durée 1,85 s** (segments réels : 2,02 s et 2,21 s) et le seuil 0,11 trop strict (distances réelles 0,130 et 0,119 au bon template « Couper Phénix »). Correctif : durée portée à **2,5 s** (comme les lettres OTAN) et seuil **commandes = 0,135** distinct du seuil OTAN 0,11. Vérifié sur les deux WAV : `match = ('Couper Phénix', 0.13/0.119)` → arbitrage → intention `mute_mic` ; l'aide « Que puis-je dire ? » reste `show_help` (pas de faux positif). 3 tests (`tests/test_command_net.py`), 20 tests ciblés verts.
- **Autres retours du même fichier (à triage)** : (a) correction parfois non appliquée puis réapparaît comme seul choix, (b) majuscules au milieu/en début de mot, (c) entrée en mode épellation difficile, (d) redire la même chose redonne la même hypothèse, (e) espaces après signes spéciaux (parenthèse, tiret), (f) rattrapage grammatical « pas comme imaginé ».
- **Retour sur validation (02/12)** : suggestions grammaticales désormais **boutonnées dans la fenêtre de correction**, accrochées au mot fautif, avec `ShadowBuffer.current_sentence()` qui renvoie la phrase + ses segments ; `replace_last_n()` efface les N souffles concernés puis réinjecte la phrase corrigée (audio concaténé, journal `replace_last_n` / `grammar_replacement_applied`). 4 tests ciblés (35 verts), ruff 0 erreur. Le vrai « Corriger \<texte\> » arbitraire reste l'issue UIA à part.
- **Retour terrain 02/12 (`Dicté de test.txt` + logs)** : le contrôle grammatical tournait bien (`grammar_check`) mais **hint vide** pour « plusieur » (le wrapper `pygrammalecte` désactive `bSpellSugg`) et **faux positif** « sept fois impossible → impossibles ». Correctifs : `GrammalecteChecker` récupère les suggestions via `grammalecte.GrammarChecker("fr").getSpellChecker().suggest()` → `plusieur → plusieurs`, et filtre les alertes d'accord de nombre sur « N fois ». Vérifié sur la phrase réelle : `plusieur → plusieurs` proposé, faux positif supprimé. 2 tests ciblés (9 verts). Limite confirmée : « une phrase dicter » n'est pas détecté (infinitif valide hors contexte) — demande une reconstruction de la phrase, pas un moteur de règles texte.
- **Validation finale** : suite complète de jalon → **199 passed, 0 failed** (première suite entièrement verte, le `cmd_oups` préexistant est corrigé). Ruff 0 erreur.
- **Exigence 3 FAITE** : bouton **« 🔊 Écouter »** dans la fenêtre de correction (`CorrectionWindow`) — rejoue `ShadowSegment.audio_pcm` à 16 kHz via `sounddevice`, **micro coupé pendant la lecture** puis rallié par un `QTimer` (sauf si l'utilisateur est en mute/veille) ; événements `replay_started`/`replay_finished`/`replay_unavailable`/`replay_failed`. 4 tests (`tests/test_replay.py`).
- **Anomalie préexistante `cmd_oups` CORRIGÉE À LA CAUSE** : `OUPS_COMMANDS` ne contenait pas la forme courte « oups » — `HybridPunctuationProcessor.process("Oups !")` classait donc l'intention en `DICTATION`. Ajout de `"oups"` (les variantes avec ponctuation passent via `command_keys`) → `test_phase1::test_user_voice_calibration_samples_if_present` passe désormais **sur la machine de l'utilisateur** (31 tests ciblés verts). Le test n'a pas été affaibli.
- **(f) FAIT** : métrique de qualité `postprocess/suggestion_metrics.py` (`top_k_contains` insensible accents/casse, `quality_counts`) — on ne mesure plus le 9/9 mais la présence du bon mot dans le **top-3 / top-9** ; outil local `tools/bench_suggestions.py` qui compare `greedy` vs `PHENIX_BEAM=1` sur des WAV réels (latence `total_ms`/`beam_ms`, top-3/9, origines, rapport JSON). 4 tests (`tests/test_suggestion_metrics.py`) ; suite **194 passed, 1 failed préexistant**. Le bench n'a **pas** été exécuté ici (aucun segment terrain fourni) : c'est la mesure à faire côté utilisateur pour décider d'activer le beam par défaut.
- **(c) FAIT (beam search optionnel, désactivé par défaut)** : `transcribe(..., beam_alternatives=False)` et variable `PHENIX_BEAM=1` activent deux **hypothèses complètes forcées** à partir des meilleurs seconds choix (`select_beam_candidates`), en réutilisant les snapshots du KV-cache ; temps mesuré dans `TranscriptionResult.beam_ms`. Le décodeur glouton reste le chemin par défaut, toute erreur en mode beam est absorbée. Fonctions pures `apply_decode_constraints` / `select_beam_candidates` extraites et testées (3 tests) ; suite **190 passed, 1 failed préexistant**. À bench sur le terrain : latence (cible <400 ms) et présence du bon mot dans le top-3.
- **(e) FAIT (contexte dynamique)** : `ShadowBuffer.recent_context()` remplace le nombre de souffles fixe — on remonte jusqu'à la **fin de la phrase en cours** (`. ! ? …` ou saut de ligne), quel que soit le nombre de segments, avec plafond de **400 caractères** tronqué par mots entiers ; `build_contextual_prompt()` injecte ce contexte dans l'`initial_prompt` de Whisper, et `recent_context()` alimente aussi l'arbitrage et le contrôle grammatical (plus le `recent_text(3)` figé). `build_contextual_prompt` a 3 tests, `recent_context` 3 tests ; suite **187 passed, 1 failed préexistant**. Ce chantier est compatible avec le futur « Corriger \<texte\> » (détection UIA dans la fenêtre cible, déjà au roadmap mais sans issue dédiée).
- **(d-grammaire) FAIT (premier incrément)** : contrôle grammatical **inter-souffles** optionnel via une interface `GrammarChecker` (`postprocess/grammar.py`) — `NoOpGrammarChecker` par défaut, `GrammalecteChecker` si `pygrammalecte` est installé (extra `grammar`, wrapper BSD-3-Clause autour de Grammalecte GPLv3, 100 % local, désactivable avec `PHENIX_GRAMMAR=0`). Appel **uniquement à l'ouverture de « Corriger ça »**, sur les 3 derniers souffles concaténés (`ShadowBuffer.recent_text`), résultat journalisé (`grammar_check`) et affiché comme **simple indication** dans la fenêtre (jamais appliqué automatiquement). Signal Qt `correction_opened` étendu à 5 arguments ; note ajoutée au CONTRIBUTING. 5 tests (`tests/test_grammar_adapter.py`) ; suite **182 passed, 1 failed préexistant**.
- **(b) FAIT** : `merge_agreement_alternatives()` place désormais les hypothèses STT en tête et plafonne les variantes Lexique383 à 2, après elles ; `sort_by_origin()` (`suggestion_origins.py`) relègue les combinaisons de 2 après les substitutions unitaires et les accords ; l'indicateur ✅9/9 de la fenêtre de correction est remplacé par un indicateur d'origine/qualité (« N hypothèse(s) STT · N combinaison(s) · N accord(s) »). Test `test_agreement_variants` adapté + test de tri ; suite **177 passed, 1 failed préexistant**.
- **(a) FAIT (sous-tâche suivante)** : nouveau module pur `postprocess/suggestion_origins.py` qui étiquette chaque suggestion `stt-unit` / `stt-combo` / `agreement` / `symbol` (distinction unité/combinaison déduite du texte, sans modifier Whisper). Les origines sont ajoutées à `ShadowSegment`, journalisées dans `inject_text` et dans un nouvel événement `suggestions_shown` (raw_stt, texte retenu, alternatives **finales** — y compris variantes d'accord et symboles, absentes des logs précédents), et affichées sous forme de badge `[S]/[C]/[A]/[⇄]` dans `CorrectionWindow` (+ origine complète en infobulle). Signal Qt `correction_opened` étendu à 4 arguments. 5 tests (`tests/test_suggestion_origins.py`) ; suite **176 passed, 1 failed préexistant**.
- **Constat utilisateur** : les suggestions de « Corriger ça » sont souvent très mauvaises comparées à Dragon ; l'utilisateur a observé que Dragon propose en premier choix la bonne orthographe de « corriger », probablement grâce au texte environnant et à une comparaison audio. L'aide locale Dragon confirme : modèle **linguistique statistique** prédisant les mots probables, mis à jour depuis les séquences dictées (DRA), documents et e-mails ; **« Dragon apprend de vos corrections et utilise les mots corrigés lors de leur dictée suivante »** ; ajout automatique des mots corrigés au vocabulaire activé par défaut ; modèle acoustique mis à jour avec jusqu'à 180 min d'audio + toutes les corrections. Différence visée : chez Phénix **rien n'est appris sans validation explicite** (Oups détruit l'audio, corrections texte jamais envoyées à l'audio, snapshot avant apprentissage).
- **Issue #23 créée** (label `bonne-premiere-contribution`) avec sous-tâches : 0 diagnostic, (a) origine des suggestions, (b) ne plus forcer 9 / replacer variantes d'accord, (d) boucle corrections validées (lien #5), (e) contexte dans `initial_prompt` et classement, (c) beam search + latence, (f) métrique top-3/top-9, exigence 3 « Écouter le segment ». Ordre : 0 → a/b → d/e → c/f → 7.
- **Diagnostic effectué sur `logs/dictation_debug.jsonl` (1397 lignes, script `%TEMP%\opencode\diag_suggestions.py`, lecture seule)** :
  - Distribution du nombre d'alternatives : 0→197, 1→282, 2→81, **3→407**, 4→55, 5→42, 6→146, 7→70, 8→24, **9→93** : le quota 9 n'est atteint que dans 6,7 % des cas ; le problème est la **qualité des 1 à 3 suggestions réelles**, pas le remplissage.
  - 10 cas où « Corriger ça » a été dit : suggestions = substitutions de sous-mots ou ponctuation, souvent avec mot correct **absent** (`Pergune` → `Pergine` / `Perguune` / `Vergune`), doublons (`Félixélix Hoppo`), bruit (`Fénix est goodout`, `Épeuse- ça`), ou simple virgule finale (`Cela semble marcher correctement,`).
  - Suggestions les plus fréquentes : `corrriger ça`, `corrige ça`, `eacer ça`, `eace ça`, `criger ça` — toutes des altérations de sous-mots, pas des hypothèses linguistiques.
  - **Limite importante** : `dictation_debug.jsonl` et `session_trace.jsonl` journalisent `arbitrated.ranked_alternatives` **avant** `merge_agreement_alternatives()` et avant les choix de symboles : les suggestions **réellement affichées** ne sont pas journalisées. La sous-tâche (a) (ajouter l'origine + la liste finale au journal) est donc un prérequis pour un diagnostic fiable.
  - `agreement_variants()` fonctionne bien (60 917 formes dans `lexique_accords.tsv` ; « Deux dictées focales. » → 5 variantes réelles) mais ces variantes n'apparaissent pas dans les logs, ce qui confirme la limite ci-dessus.

### 23. CI verte : ruff épinglé, 18 erreurs corrigées, 36 fichiers formatés (30/11)
- Suite à la découverte que le ruff d'Hermès (`0.17.6`, 149 erreurs / 36 fichiers à reformater) n'était pas celui du projet : **épinglage `ruff>=0.6,<0.7`** dans `pyproject.toml` (extra `dev`) et `.github/workflows/ci.yml` (`722d694`).
- Vérifié avec ruff **0.6.9** installé à part (`%TEMP%\opencode\ruff069`) : 18 erreurs préexistantes corrigées — `ctypes.WinDLL` déplacé **après** les imports de `main.py` (12 × E402), imports `numpy`/`CHUNK_SAMPLES`/`SileroVAD` inutilisés retirés, `ProcessedUtterance` importé dans `test_phase1.py` (F821), `f` inutile retiré dans `build_mfa_corpus.py`.
- **`ruff format src tests tools`** appliqué : 36 fichiers reformattés, 16 inchangés. Contrôle final : `ruff check` → **0 erreur**, `ruff format --check` → **52 fichiers déjà formatés**.
- Validation : `pytest -q` → **171 passed, 1 failed préexistant** (`test_phase1` cmd_oups). Aucun changement de comportement (formatage uniquement).

### 22. Issue #18 — 1re PR : table intent -> handler et tests de routage (30/11)
- **Choix** : sans sous-agent (economie de jetons) ; decoupage en PR : (1) table + tests, (2) services `correction.py`/`mic_state.py`, (3) suite.
- **`main.py` refactoré** : `_stt_worker_loop` passe de **577 à 180 lignes** ; `PhenixVoiceController` de **1242 à ~854 lignes**. Les 16 branches `if processed.intent == ...` sont extraites en fonctions module `_handle_*` (`ctrl` au lieu de `self`) dans une table `_INTENT_HANDLERS = {VoiceIntentType.X: _handle_x}` ; `dispatch_intent(ctrl, processed, result, segment, arbitrated)` applique le filtre mode épellation (retour `False` = ignoré) puis appelle le handler. Le `continue` de la boucle après `dispatch` remplace les 16 `continue` des branches ; le `continue` interne de la commande de casse épellation devient `return`. Comportement identique (aucune logique métier modifiée).
- **Nouveaux tests** `tests/test_intent_routing.py` (7 tests) : table exhaustive (16/16 intentions, aucun handler orphelin), dispatch mute, sleep/wake, filtrage épellation, `APPLY_CORRECTION` autorisé seulement si correction ouverte, commande de casse sans injection, intention inconnue sans effet. Aucun GPU/microphone requis (contrôleur `SimpleNamespace`).
- **Validation** : suite complète `pytest -q` → **171 passed, 1 failed préexistant** (`test_phase1` cmd_oups, hors sujet, identique à l'état avant refactoring). Le ciblé `test_intent_routing.py + test_hotkeys.py + test_phase1.py` → 17 passed, même échec préexistant.

### 21. Presentation multi-plateformes harmonisee et clarification CONTRIBUTING (30/11)
- **Etat du depot au demarrage** : `ab6355a` (CI GitHub Actions Windows 3.11/3.12 + ruff + templates PR/ISSUE, issue #1 pourtant encore **ouverte**) et `44450b1` (journal de cette session) — travaux realises ailleurs, repris ici sans conflit.
- **Demande utilisateur** : ne plus dire « l'application tourne sous Windows » mais « pour l'instant sous Windows, avec l'objectif Linux et macOS » dans la description du depot et la documentation.
- **Modification unique poussee `cd381cf`** : description GitHub (`gh repo edit`) + `pyproject.toml` + `README.md` (titre, encart plateformes, statut) + `CONTRIBUTING.md` (pre requis Windows actif + encart permettant aux contributeurs Linux/macOS de travailler sur `audio/`/`stt/`/`postprocess/` (pur Python sans installer l'application, issues #19/#22) + `docs/ARCHITECTURE.md` (nouvelle section **3.4 Portage Linux/macOS** : portable vs Windows-specific). Les 4 messages de recrutement deja publies dans `docs/APPEL_CONTRIBUTEURS.md` restent intacts (ils decrivent l'etat au moment de la publication).
- **Issue #1 mise a jour** : ajout du point 4 (CONTRIBUTING a clarifier pour les contributeurs Linux/macOS — point souleve par gabi7756 et mathieu sur developpez.net le 29/11) + matrice CI Linux/macOS quand le portage sera pret.
- **Raison retrouvee de la modification de CONTRIBUTING** evoquee par le modele precedents dans l'historique : le guide disait « Prerequis Windows 10/11 » et « Lancer .\Lancer_Phenix_Voice.bat » — cela écartait le contributeur Linux (mathieu) alors que les modules audio/STT/post-traitement sont du pur Python testable sans installer l'application. C'est desormais corrige.
- **Prochaine** : attaquer l'issue #18 (decoupage du controleur 1242 lignes), sans sous-agent (choix utilisateur, economie de jetons), en PR decoupees : table intent -> handler d'abord.

### 20. Issue #22 macOS, compression de PROMPT_REPRISE, nettoyage code mort (#2) et commentaires complets sur 34 fichiers (29/11)
- **Message de correction publié sur developpez.net** par l'utilisateur ; ouverture dans la foulée de l'**issue #22** (`dette-technique` : portage macOS symétrique à #19 — `CGEvent` + permissions Accessibilité/TCC, `onnxruntime` conditionnel, abstraction `TextInjector` 3 OS reliée à #18, matrice CI 3 OS reliée à #1).
- **Compression de `PROMPT_REPRISE.md` (`8904635`)** : sections 1-3 stables conservées, section 4 ramenée à ~12 lignes (état actuel + tâche immédiate + prochaines étapes uniquement) ; l'ancienne section 4/4bis intégrale a été archivée en **Annexe A** de ce journal.
- **Nettoyage du code mort — issue #2 (8/8 points, commit `8885806`, `Closes #2`)** : suppression de `_edit_distance_at_most_two` (`punctuation.py`), `_close_help` (`main.py`), `capture.is_paused` (`capture.py`), `vad.is_speaking` (`vad.py`), `VK_RIGHT` (`shadow_buffer.py`) ; variables déballées non lues remplacées par `_` (`new_seg`, `best_combined`, `first_core`) ; `getattr(processed, "target_arg"/"choice_index", None)` remplacés par accès directs dans `main.py`.
- **Passe complète de commentaires & docstrings pour les contributeurs externes (`8885806`)** : docstrings de modules, classes et fonctions/méthodes + commentaires en ligne ciblés sur l'ensemble des **34 fichiers Python** (`src/phenix_voice/**` et `tools/**`). Contrôle AST automatique : **0 docstring manquante sur les 34 fichiers**, `py_compile` OK, retrait d'un BOM UTF-8 parasite sur `tools/lora_train.py`.
- **Validation** : `pytest -q` → **164 passed, 1 failed préexistant** (`test_phase1` sur `cmd_oups`, hors sujet).

---

## Annexe A20/11 - Ancienne section 4 / 4bis de PROMPT_REPRISE.md (archivee le 20/11, remplacee par un resume court)

### 4. État d'Avancement Actuel & Prochaine Tâche Immédiate
- **Phases terminées** :
  - [x] **Phase 0** : Cadrage, docs, repo GitHub `phenix-voice`.
  - [x] **Phase 1** : Audio/VAD+AGC, **Whisper Large-v3-Turbo FP16 DirectML (AMD RX 5700 XT, no CUDA)**, calibration/empreintes DTW, dictée directe `SendInput`, HUD *No-Focus*.
  - [x] **Phase 2 (+ itérations)** : *Shadow Buffer* (dernier segment), arbitre de plausibilité, contrôle micro 3 états (`Phénix écoute/repos`, `Couper Phénix`, `F8/F9`), correction **Apprendre vs Annuler sans apprendre** avec validation explicite, aide « Que puis-je dire ? », correction manuelle, 100% offline (`local_files_only`), ponctuation finale auto non forcée (point/virgule), **mode épellation NATO** (+ `chiffre X` / `en lettres|mot X`), commande **« C’était une commande »** (annule segment écrit à tort), HUD garde correction ouverte en veille/mute et se redimensionne.
  - [x] **Étape 1 de la roadmap validée (13/11, commit `38a4d3b`)** : **aucune ponctuation automatique** du modèle (`strip_auto_punctuation`), **casse intelligente inter-souffles** (`adapt_chunk_to_context` : majuscule seulement au début/après `. ! ? …`), **classification correction règle-de-texte vs acoustique** (`is_textual_only_correction` → `kind="textual"` sans WAV, jamais dans l'apprentissage audio).
  - [x] **9 choix effectifs + signal (13/11, commit `086cdbe`)** : `build_alternatives` (substitutions unitaires puis **combinaisons de 2**, seuil 0.01, quota 9) + libellé **✅ 9/9 / ⚠️ X/9 / ❌ 0/9** dans la fenêtre « Corriger ça ».
  - [x] **Jalon 14/11 (commit `aebcb4e`, suite 101 tests)** : **studio mixte 50 prompts** (26 mots OTAN `nato_*` + 12 phrases corpus `corpus_*`, démarrage au 1er non enregistré + « ⬅️ Précédent ») ; **filet acoustique d'épellation** (`spelling_with_acoustic_net` : STT → `match_nato_letter` → rejet explicite) ; **commandes de casse** (« Majuscule / Tout en majuscules / Fin majuscules » + minuscules, singulier/pluriel acceptés) ; **variantes d'accord** dans « Corriger ça » via **Lexique383 compilé** (`resources/lexique_accords.tsv`, 28 776 familles, texte dicté reste correct par défaut).
- **Correctifs (état actuel)** : champ correction éditable + sync texte + restauration focus cible avant remplacement ; fix double `?`/ponctuation dictée. **Régression d'injection « dernier caractère répété » RÉSOLUE à la racine** (11/11) : cause = pipeline d'entrée du **Bloc-notes Windows 11** (bug système connu — reproductible uniquement sur cette app, `SendInput` correct partout ailleurs : Notepad++, LibreOffice, Word, Edge/Brave/Chrome 18/18, contrôles Win32). Correctif = **double chemin automatique** dans `injector.py`/`shadow_buffer.py` : classe `Notepad` → chemin « messages » (`WM_CHAR` + `WM_KEYDOWN/UP`, repli `SendInput` auto), sinon `SendInput` ; surcharge `PHENIX_INJECTION_PATH` ; trace `send_path`/`target_class` dans `logs/injection_trace.jsonl`. Bloc-notes 24/24 avec correctif (50 % avant).
- **Traçabilité & profil** : `logs/session_trace.jsonl` + audio `user_data/session_audio/seg_*.wav` (rotation 300) ; **`logs/injection_trace.jsonl`** (journal de session par action : injections/effacements/entrées/sélections/remplacements + commandes reconnues/exécutées, états/session, horodaté avec `session_id`, fenêtre cible, corrélation segment/audio ; diagnostics par action/lot `events_requested/inserted`, `send_ok`, `batch_results`, dernier caractère injecté, **`send_path`** = `messages`|`sendinput`|`sendinput_fallback`, `target_class`) ; snapshots auto `user_data/snapshots/` (`demarrage`, `avant_correction`). **LoRA non actif** : corrections = données WAV/log dans `user_data/corrections_learned/` (2 conservées). **Banc d'essai versionné `tools/injection_bench.py`** (+ `tools/bench_web.html`) : modes `tk ed np fix fix2 npp nppw lo low wordb wordk edge chrome brave both`, relire du texte reçu, balayage des apps de test en début/fin de série (`sweep_test_apps`).
- **Prochaine tâche immédiate (roadmap RÉORDONNÉE le 15/11 — décision utilisateur : l'entraînement remonte en tête)** :
  - **FAIT 15/11 (a)** : ~~rapport d'inventaire de l'aide Dragon~~ → [`docs/INVENTAIRE_DRAGON_15.md`](docs/INVENTAIRE_DRAGON_15.md) (210 fonctionnalités sur 8 thèmes, `[DÉJÀ]/[PARTIEL]/[ABSENT]`, Top 14 + sous-section citation UIA) ; discussion **fonctionnalités absentes + lexique multi-langues / SQLite** toujours ouverte (position agent : SQLite pertinent étape 5, pas avant).
  - **FAIT 15/11 (b)** : **2 échecs du test diagnostiqués + corrigés, commit `cc2c4e5`** (JOURNAL session 13) : forme orale = **fragment par diff** (`split_spoken_fragment`, repli phrase entière si fragment inexploitable), curseur **partagé** entre les 2 champs miroirs (le dernier champ touché gagne), champ épellation **60 px remonté en haut**, log `edit_field_clicked` (diagnostic de clic à distance) → **141 passed, 3 deselected**.
  - **FAIT 17/11 (c)** : **Studio + raccourcis** (JOURNAL §13, `e117040`) : arrêt automatique VAD + enchaînement auto (plus aucun clic « Arrêter ») ; **accès au Studio depuis l'app** (bouton 🎙️ + « Ouvrir le studio », dictée en veille/réveil) ; **F8/F9 réparés** (callback protégé — une exception tuait le listener pynput, focus non en cause). **FAIT 17/11 (d)** : **mode « Lecture guidée » zéro clic** au Studio (`f70cfcc`, §14) : auto-validation par similarité texte + « j'ai fourché » vocal + file ⚠️ révision, jamais de moyenne d'essais ratés → **158 passed**. Reste studio/correction : enregistrement de la reformulation (exigence 2) + bouton « Écouter le segment » (exigence 3).
  - **FAIT 19/11 (e)** : **bug « mute vocal → F8 ne rallume pas » corrigé à la racine** (JOURNAL §16) : `source="hotkey"` de `hotkeys.py` arrivait dans `**details` de `toggle_mute` → `log_action` recevait `source` en double (`TypeError`) **après** la bascule → le repli `except TypeError` rappelait le callback → **2e bascule qui annulait la 1re = F8 sans effet** (zéro `source=hotkey` au journal) ; même défaut sur F9 ; `mute_mic_completely` envoyait `action=` en doublon (exception 19:36:23). Fixes : `details.pop("source", ...)` dans `toggle_mute`/`toggle_sleep`, kwarg `action=` → `via="voice_command"`, **replis TypeError supprimés** dans `hotkeys.py` ; +3 tests → **163 passed** (1 échec préexistant `test_phase1` hors sujet, vérifié sur arbre propre).
  1. **Étape 5 — ENTRAÎNEMENT DU MODÈLE (REMONTÉE en 1re position, demande utilisateur 15/11 : la fatigue dégrade la reconnaissance)** : corpus de **textes naturels dictés** couvrant les phonèmes FR (plusieurs occurrences chacune) → alignement forcé **MFA local** → **LoRA Whisper FR** (gel encoder bas, couches hautes + decoder ; augmentation speed/pitch/SpecAugment) ; ~~ROCm Windows preview à valider en premier~~ → **VALIDÉ 15/11 (JOURNAL session 13 §7)** : venv isolé `%TEMP%\opencode\venv-rocm` + `torch 2.14.0+rocm10.1.0` (wheels multi-arch AMD, `gfx1010` **natif**, aucun override) → **GPU visible, HIP 7.16, fp16 3,84 TFLOPS, SDPA+backward OK, AdamW 12,3 ms/step, bloc Transformer Whisper 429 ms/1,05 Go** — la RX 5700 XT (8,6 Go, bf16 OK) est apte au **LoRA** (full FT 3 B exclu). ~~Banc LoRA réel~~ → **VALIDÉ 15-16/11 (JOURNAL session 13 §7bis)** : `tools/lora_bench.py` + stack `transformers 5.23`/`peft 0.21` dans `venv-rocm` + poids safetensors `openai/whisper-large-v3-turbo` en cache ; **shim PEFT↔Whisper** (retire `input_ids`/`inputs_embeds`=None) + **patch variable-length** (segments < 3000 trames) ; **LoRA q/v r=16 = 0,40 % (3,28 M)** ; **config réelle retenue : bf16 + 500 trames + batch 8 = 2,21 s/step, 6,31 Go, ~13 000 segments/heure** (fenêtre 30 s padée = 6,46 s/step ; 2 000 segments ≈ 9 min/passage, pas 3,6 h). Reste : ~~corpus de textes naturels dictés~~ → **CORPUS CRÉÉ 16/11 (JOURNAL session 13 §9)** : `docs/CORPUS_ETALONNAGE.md` + `corpus/etalonnage.txt` (384 phrases, 35 unités phonémiques couvertes, ~20 min de lecture, contrastes quasi-minimaux en contexte, 12 phrases studio réutilisées) → **~~alignement MFA local~~ MFA INSTALLÉ 16/11 (JOURNAL session 13 §10)** : micromamba + `%TEMP%\opencode\mfa-conda` (MFA 3.4.3 + kalpy + Kaldi, conda-forge), modèles `french_mfa` (dict 105 731 mots + acoustique + G2P) ; **OOV corpus = 21 mots/2 965** (G2P → dictionnaire étendu) → `mfa validate` → **script d'entraînement LoRA réel ÉCRIT + SMOKE TEST OK 16/11** (`tools/lora_train.py`, manifeste JSONL, shim + patch variable-length + config bf16/batch 8 du banc ; exit 0, perte 7,41→6,96 sur 3 pas, adaptateur 13 Mo, labels SOT/EOT vérifiés — JOURNAL session 13 §11) → ~~fusion + ré-export ONNX~~ **FAIT 18/11 (JOURNAL §15)** : entraînement complet OK (540 pas / 10 passages, perte 3,0454 → 0,0032, 30 pauses thermiques ADL) + **`tools/export_onnx.py`** (fusion `merge_and_unload` → export optimum **`-with-past`** en fp32 → conversion fp16 maison poids f16/IO f32 → patch encodeur dynamique **extrait en `stt/onnx_dynamic_encoder.py`**, delta 0.00000 vs historique) → **`models/finetuned/`** (3 graphes) **branché dans `engine.py`** (`finetuned_dir`, repli cache HF si incomplet) ; transcription base vs LoRA testée OK (`corpus_02` → « sœur »), **158 passed** ; **reste : validation terrain à froid de l'app** ; contrainte 13/11 : jamais d'anglais sans accent, cible Francophones. **Exigence manuel validée 16/11 (CAHIER_DES_CHARGES Module 3)** : le manuel doit prévenir l'utilisateur qu'il devra faire une **lecture initiale** (durée à estimer plus tard) puis laisser le système s'adapter à sa voix — **ce temps d'adaptation ne doit pas dépasser 1 h (1 h 30 max) d'immobilisation du poste** (débit mesuré largement suffisant) ; **phase 2 ensuite : adaptation « au fil de l'eau »** (boucle d'entraînement consommant `user_data/corrections_learned`/Action A — la collecte existe, la boucle reste à écrire). **Exigence livraison validée/précisée 16/11 (CAHIER_DES_CHARGES Module 3)** : même degré d'adaptation en version publique ; tout embarquer dans l'installateur **pas obligatoire** — téléchargement au **premier démarrage** acceptable, mais l'aide/manuel devra expliquer **le rôle de chaque téléchargement** et prévenir l'utilisateur de **ce que l'installateur est en train de faire** (aucune installation externe type Conda/pip demandée à l'utilisateur).
  2. **Étape 2 — épellation (RESTE ; code FAIT : diagnostic `8dbecbc`, accents `b113846`, filet+casse+studio `aebcb4e`, 5 correctifs `79149e1`)** :
     - ✅ Diagnostic 4 essais « Mike » : STT = `Veilk`/`Make.`/`Bank.` — décodage EN testé et **écarté** (accent FR des utilisateurs, test concluant négatif) ;
     - ✅ Fix énoncés doublés (`collapse_repeated_utterance`) : « Mode épellation ×2 », « Corriger ça ×2 » réparés ;
     - ✅ Filtre utile (`spelling_from_result` : alternatives du STT + `_nato_fuzzy` écart≤1) + **rejet explicite** (`spelling_rejected`, plus de silence) ;
     - ✅ **Filet acoustique branché** (`spelling_with_acoustic_net` + `match_nato_letter`) + commandes de casse + variantes d'accord + studio 50 prompts (`aebcb4e`) ;
     - **À FAIRE : enregistrement studio par l'utilisateur** (26 mots `nato_*` + 12 phrases `corpus_*` — manifest actuel : aucun, indispensable au filet OTAN) ;
     - **À FAIRE : commandes de navigation en mode épellation** (curseur gauche/droite, suppr caractère — nouvelles intentions + injection de touches).
  3. **« Corriger ça » + « Corriger \<texte\> » (choix utilisateur 15/11 : APRÈS l'entraînement)** : « Corriger ça » cible la **sélection actuelle du document si elle existe** (même sans rapport avec le dernier souffle), sinon le dernier souffle ; « Corriger \<texte\> » = recherche d'un texte **n'importe où dans la fenêtre** (UIA TextPattern, sans OCR) avec **gestion des occurrences multiples** (numérotation des instances façon Dragon). Même chantier que l'idée utilisateur « sélectionner des parties de souffle / mots entre deux souffles » (reconnaître un texte **hors fragments**) ; inventaire Dragon : priorité n°1 des absentes.
  4. **Étape 3** : cohérence inter-souffles v1 complète (accords au 2ᵉ passage).
  5. **Étape 4** : panneau « C'était une commande » trié par **proximité phonétique**.
- **Anomalies forensiques 12/11 ouvertes (détail §4bis + JOURNAL session 9)** : latence médiane 498 ms / p90 673 (cible <400 ms tenue sur courts) ; « Écoute, »/« A la ligne » dictés ; 2 souffles vides ; « Oups » mal classé.
### 4bis. Point de Reprise Exact (mis à jour EN COURS de tâche, pas seulement en fin de session)

> **Protocole anti-interruption** : à chaque début de tâche, je mets à jour ce bloc (« en cours ») ;
> à chaque jalon/jour, je commit+push. Si tu ouvres une session neuve, ce bloc + la dernière entrée
> de `JOURNAL_DE_BORD.md` + `git status`/`git log --oneline -5` suffisent à reprendre sans mémoire.
> Dans la même conversation, je reçois aussi l'historique (résumé de session) et je vois l'interruption.

- **État au 15/11 (session 13) — roadmap réordonnée** : fixes des 2 échecs **FAIT (`cc2c4e5`)** → **1. Étape 5 ENTRAÎNEMENT en tête** (ROCm Windows preview d'abord, puis corpus MFA + LoRA) → 2. reste étape 2 (studio 38 prompts + navigation épellation) → 3. « Corriger ça » (sélection sinon dernier souffle) + « Corriger \<texte\> » (UIA, occurrences) → 4-5. étapes 3 → 4. Décisions 15/11 : forme orale = **fragment par diff** (idée ultérieure « sélection de parties de souffle » = chantier citation UIA) ; curseur = **partagé entre les 2 champs miroirs** ; clics journalisés (`edit_field_clicked`) pour le prochain diagnostic terrain.
- **Exigences Studio/correction (demande utilisateur 16/11, CAHIER_DES_CHARGES Module 3)** : **(1)** pouvoir **rouvrir le Studio depuis l'application principale** à volonté pour refaire/compléter **tout le corpus** (384 phrases comprises) — **FAIT 17/11 `e117040`** ; **(2)** depuis « Corriger ça », après adaptation du texte, **enregistrer tout de suite l'audio de la reformulation** (le Studio prend la correction comme texte attendu) ; **(3)** bouton **« Écouter le segment »** dans l'interface de correction pour juger si ça vaut le coup de corriger ou si le segment est à jeter — l'audio existe déjà (`ShadowSegment.audio_pcm`, 25 derniers souffles) ; **(4)** **enregistrement moins long (retour 17/11, « extrêmement long, 70/434 »)** : **FAIT 17/11 `f70cfcc`** — mode **« Lecture guidée » zéro clic** dans le Studio (auto-validation par similarité texte, « j'ai fourché » vocal pour rejeter, file ⚠️ révision, jamais de moyenne d'essais ratés — JOURNAL §14 ; manifeste existant préservé).
- **Immédiat** : ~~valider ROCm~~ **VALIDÉ 15/11** (§4) ; ~~banc LoRA~~ **VALIDÉ 15-16/11** (`tools/lora_bench.py`, config bf16 + variable-length + batch 8 = **~13 000 segments/heure**, §7bis) ; ~~corpus~~ **CRÉÉ 16/11** (`corpus/etalonnage.txt` 384 phrases + `docs/CORPUS_ETALONNAGE.md`, §9) ; ~~MFA local~~ **INSTALLÉ 16/11** (§10 : micromamba + `%TEMP%\opencode\mfa-conda`, MFA 3.4.3 + kalpy OK, modèles `french_mfa` dict/acoustique/G2P téléchargés ; pièges MAX_PATH/PATH Conda résolus) → **OOV = 21 mots/2 965** (G2P en cours → `oov_extra.dict` → dictionnaire étendu) → **`mfa validate` sur le corpus** → ~~script d'entraînement LoRA réel~~ **ÉCRIT + SMOKE TEST OK 16/11** (`tools/lora_train.py`, §11) avant de lancer l'entraînement complet.
- **FAIT 18/11 (JOURNAL §15)** : **étape 5 menée à terme** — entraînement LoRA complet OK (`adapters/lora_full`, 540 pas, perte 0,0032, surveillance thermique ADL = 30 pauses validées) → **fusion + ré-export ONNX `tools/export_onnx.py`** (venv dédié `%TEMP%\opencode\venv-onnx`, optimum `-with-past`, fp32 → fp16 maison avec réparation des artefacts `keep_io_types`, patch encodeur dynamique partagé `stt/onnx_dynamic_encoder.py` delta 0.00000) → **`models/finetuned/` branché en priorité dans `engine.py`** (repli cache HF) → transcription comparatif base/LoRA OK + **158 passed**. ~~Immédiat : validation terrain à froid~~ **FAITE 18/11** (modèle finetuné chargé, dictée + commandes OK) → commit/push `f3b56c3`.
- **FAIT 19/11 (JOURNAL §16-17)** : **(a) bug « mute vocal → F8 ne rallume plus le micro » corrigé et validé au terrain** — cause racine : `source="hotkey"` (hotkeys.py) dans `**details` → `TypeError` dans `log_action` après bascule → repli `except TypeError` = **2e bascule annulant la 1re** (F8/F9 inefficaces) ; + `mute_mic_completely` : `action=` en doublon. Fixes : `details.pop("source", ...)`, `via="voice_command"`, replis TypeError supprimés ; commit `16bf23c`. **(b) garde-fou DTW « Virgule » → « Au repos » corrigé** — `is_phenix_command()` (union des index `*_KEYS`) filtre les templates non-Phénix dans le court-circuit de `plausibility.arbitrate` + seuil DTW 0,16 → 0,11 ; commit `a41117f` ; **164 passed** (1 échec préexistant `test_phase1` cmd_oups, hors sujet).
- **FAIT 19/11 (JOURNAL §18)** : **préparatifs d'ouverture communautaire** — démarche discutée puis appliquée : **licence GPLv3** (`LICENSE` + `pyproject.toml`), **CONTRIBUTING.md**, README mis à jour (roadmap + avertissement transparence), **dépôt GitHub passé PUBLIC**, `docs/APPEL_CONTRIBUTEURS.md` (4 messages : Tech for Good, Reddit, forum FR, court — transparence « 100 % IA supervisée par un auteur formé au développement il y a ~10 ans, < 25 % terminé, cherche collaborateurs pour audit/architecture » — formulation révisée 20/11 à la demande de l'utilisateur), audit de confidentialité OK (prénom anonymisé « camille », rien de personnel dans l'historique git).
- **FAIT 19/11 (JOURNAL §18, suite)** : **audit du code** (sous-agent, scan AST 51 fichiers) → **18 issues GitHub créées** (labels `bonne-premiere-contribution`/`optimisation`/`dette-technique`/`bug`) : CI+ruff+templates (#1), nettoyage code mort (#2), `DirectTextInjector` (#3), restauration snapshots (#4), `learn_word_mapping` figé (#5), champs morts (#6), triple normalisation (#7), transitions dupliquées (#8), boilerplate routage (#9), double journal (#10), writer asynchrone (#11), `create_snapshot` asynchrone (#12), verrou `ShadowBuffer` (#13), vectorisation DTW (#14), tests manquants (#15), `except` silencieux (#16), doc vs réalité (#17), découpage controller (#18). **OpenCode Browse installé et appairé avec Brave** (browse 0.1.5).
- **FAIT 20/11 (JOURNAL §19)** : **sujet Developpez publié** (pseudo Flyjet, 5 messages) + **retours intégrés** : « infaillible » → « filet acoustique » (commit `810c37a`) ; message de correction rédigé/validé (2 faussetés Windows + DirectML corrigées, god-méthode → #18, paragraphe @mathieu) ; **issues #19** (portage Linux), **#20** (purge logs), **#21** (specs minimales) créées → **21 issues** ouvertes. **OpenCode Browse appairé avec Brave** (usage limité : économie de jetons, l'utilisateur publie lui-même).
- **En cours / Immédiat** : **reprendre les issues** — ordre choisi : doc/nouvelles issues FAIT, puis **#19 (portage)** ou **#1 (CI)** / **#2 (code mort)** / **#18 (découpage controller)** / **#15 (tests)** ; ensuite roadmap (étape 2, « Corriger ça », étapes 3-4).
- **FAIT 17/11 (`e117040`, JOURNAL §13)** : **Studio utilisable sans clic répétitif** — arrêt AUTOMATIQUE du segment par VAD (silence 800 ms, « l'arrêt est AUTOMATIQUE »), enchaînement auto après ✅/🔄 (500 ms), 🔊 Réécouter ; **accès au Studio depuis l'app** : bouton [🎙️ Studio] + commande « Ouvrir le studio » (dictée en veille pendant l'étalonnage, réveil à la fermeture) ; **F8/F9 réparés** (le focus n'était PAS en cause — hook global ; le callback tuait silencieusement le listener → try/except + trace `hotkey_seen`/`hotkey_error`, moniteur démarre avant le moteur). **Prochaine : l'utilisateur enregistre le corpus via le Studio (384 phrases + 38 OTAN/corpus) → `mfa validate` + alignement → manifeste → entraînement complet.**
- **Dernier état stable** : **`810c37a`** (20/11 : doc « filet acoustique ») — avant : `8dd0eb6` (transparence reformulée), `38f42eb` journal 18, `a41117f` fix DTW, `16bf23c` fix F8/F9, `f3b56c3` étape 5. Dépôt **public** avec **21 issues** ouvertes. Dernier run : **164 passed, 1 failed préexistant** (`test_phase1` cmd_oups, hors sujet).
- **Inventaire Dragon** : `docs/INVENTAIRE_DRAGON_15.md` (15/11) — priorités sorties : « Corriger <texte> » (citation UIA, §Module 1 à confirmer), « Corriger N segments » (à valider), étape 2 studio reste le bloqueur.
- **Jalon 14/11 APRÈS-MIDI TERMINÉ, TESTÉ et POUSSE — `79149e1` : 5 correctifs du test complet utilisateur (JOURNAL §11)** :
  - Purges : `user_data/corrections_learned/` vidé (choix « repartir à zéro ») ; `learned_rules.json` + `snapshots/` conservés. Clarifié : **aucun entraînement possible avant l'étape 5**.
  - **1** `shadow_buffer.replace_last` teste `NO_SPACE_BEFORE` (fin du ` ,il`) ; **2** épellation insérée **au curseur** (`spell_edit.insert` + positions en thread GUI + fonction pure `insert_chunk_at_cursor`) ; **3** 4 `.strip()` destructeurs → `strip("\r\n")` (espaces manuels survivent) + `_nato_space_fuzzy` (« espaces/espas/es pace » → espace) ; **4** `command_keys` accepte les symboles (forme orale « Birgule, » → `,` OK) ; **5** **DTW toujours prioritaire** (`plausibility.py` : override si `acoustic_fp_match is not None`, confiance STT ignorée).
  - 3 sous-agents parallèles (fichiers découplés) ; +30 tests ; smoke offscreen vert.
  - **Reste non traité** : STT vide + match DTW toujours ignoré (décision à prendre).
- **Jalon 14/11 TERMINÉ et TESTÉ — `aebcb4e` : studio mixte + filet acoustique + casse + variantes d'accord (JOURNAL §10)** :
  - **Choix utilisateur (question 14/11)** : dictionnaire importé = **Lexique383** (CC BY-SA 4.0) compilé en `resources/lexique_accords.tsv` (28 776 familles d'accord, 713 Ko ; zip 27 Mo hors dépôt, recompile = `tools/build_lexicon_accords.py`) ; étendue = **tous les mots inflectables**, 1 substitution/proposition depuis la fin, 9 max.
  - **`postprocess/agreement.py`** : `agreement_variants()` (seules formes réelles — « cafée » jamais proposé ; casse/apostrophes conservés) + `merge_agreement_alternatives()` (variantes en tête, puis alts STT, plafond 9) → intégré branche `DICTATION` (hors épellation, hors popup symbole) : **texte dicté écrit CORRECT par défaut**, boîte propose toutes les variantes d'accord.
  - **`punctuation.py`** : `_CASING_COMMANDS` + `spelling_casing_command()` + `SpellingCasingState` (« Majuscule »/« Tout en majuscules »/« Fin majuscules » + minuscules, **singulier et pluriel** = « s » muet, alternatives STT vérifiées ; ponctuel consommé par la 1re lettre, persistant jusqu'à « Fin … »). Wiring `main.py` : détection avant conversion NATO, log `spelling_casing_command`, accusé HUD, aide enrichie.
  - **`main.py`** : `spelling_with_acoustic_net()` (fonction appelée mais absente = arbre cassé → définie) : STT + alts → `protector.match_nato_letter` → rejet explicite ; retourne `(texte, rejet, nato_hit)`.
  - **`fingerprints.py`/`calibration_studio.py`** : routage `nato_`/`cmd_`/`corpus_`, 50 prompts, premier manquant, bouton précédent.
  - **Tests +38 → 101 passed** ; smoke offscreen vert (4 variantes exactes, casse, `CorrectionWindow` réelle 6 boutons ⚠️ 6/9, `SpellingWindow` append).
- **Jalon 13/11 — RECHERCHE DOCUMENTAIRE FAITE & CHOIX VALIDÉS (aucun code, rapport rendu, JOURNAL §7)** :
  - **Vision utilisateur confirmée** : corpus = **textes naturels dictés** couvrant tous les phonèmes FR (plusieurs occurrences chacune) → **alignement forcé MFA (local)** → le LoRA fait la moyenne des occurrences. Jamais de liste de phonèmes isolés.
  - **Choix 1 — Pipeline étape 5 = LoRA Whisper FR + MFA + augmentation** (gel encoder bas, couches hautes + decoder ; speed/pitch/SpecAugment ; full-FT seulement si corpus > ~10-20h — arXiv 2606.31722 montre full FT > LoRA *avec* 92h, MDPI 15/24 montre LoRA > full FT *en* faible ressource = notre cas).
  - **Choix 2 — Filet DTW 26 mots NATO conservé** : session studio mixte = 26 mots NATO naturels (filet immédiat épellation) + textes naturels (corpus LoRA).
  - **Choix 3 — ROCm Windows preview à valider en premier** (AMD PyTorch Preview 25.20) pour entraîner sur la RX 5700 XT ; repli CPU/Colab gratuit. DirectML = inference seulement (training non fiable).
  - Prosodie : gardée pour **étape 3** (pilote de ponctuation, cho22b) + marqueur de sévérité — pas dans l'épellation.
- **Jalon TERMINÉ, TESTÉ et POUSSE (13/11, suite) — `8dbecbc` + `b113846` : Étape 2 correctifs + accents** :
  - **Diagnostic** : les 4 essais « Mike » (23:32) = `Veilk`/`Make.`/`Bank.`×2 ; **décodage `language="en"` testé puis écarté** (rien amélioré + contrainte utilisateur : accent FR, viser les Francophones — paramètre conservé dans `engine.py` pour l'expérience seulement). Les 2 commandes ratées étaient des **doublons** (STT parfait) — pas des échecs vocaux.
  - **`rules.py`** : `collapse_repeated_utterance` (repli des énoncés doublés, matching seul, comparaison sans accents).
  - **`punctuation.py`** : wiring repli dans `process()` ; `_edit_distance_at_most_one` + `_nato_fuzzy` (« Make. » → `m`, « Bank. » reste rejeté) ; **`spelling_from_result(raw, alternatives)` → (texte, rejet)**.
  - **`main.py`** : branche épellation via `spelling_from_result` (recherche dans les alternatives du STT) ; **rejet explicite** `❌ Épellation non reconnue : « … »` + log `spelling_rejected` (fini `dictation_empty` silencieux).
  - Tests +12 (`test_command_matching.py` ×6 doublons, `test_spelling_recognition.py` ×6) → **59 passed, 3 deselected** ; smoke offscreen OK.
  - **Suite (design validé « Rapides puis calibration »)** : studio d'étalonnage des **26 lettres NATO** avec la voix de l'utilisateur (DTW, manifest `user_data/calibration/`) → puis navigation en mode épellation.
- **Jalon TERMINÉ, TESTÉ et POUSSE (13/11) — `38a4d3b` + `086cdbe`** :
  1. **Analyse forensique de la session du 12/11 soir (demande prioritaire) — RENDUE** : périmètre 93 souffles (blocs 22h+23h ; bloc 21h = 10/11 exclu). Dysfonctionnements : 9 alts jamais atteintes (distribution 1→12, 2→23, **3→50**…), aucun signal <9, 4 échecs épellation NATO 23:32 (`"Veilk !"`, `"Make."`, `"Bank."` → mots inconnus jetés → `dictation_empty`), « Mode épellation ×2 » et « Corriger ça ×2 » cassés par énoncé doublé (`select_word not_found`), latence médiane 498/p90 673/max 969 ms, « Écoute, »/« A la ligne » dictés, 2 souffles vides, « Oups » classé dictée ; 0 exception, Notepad 12/12, `revise_cmd` OK. **Détail complet : JOURNAL session 9.**
  2. **Étape 1 (`38a4d3b`)** : `postprocess/coherence.py` (`strip_auto_punctuation` avec protection chiffres, `adapt_chunk_to_context`, `is_textual_only_correction`) ; refactor `punctuation.py` (`_format_core`/`format_dictation`/`format_alternatives`, sans mutation d'état) ; `main.py` (`previous_text=recent_ctx`, nettoyage alternatives après arbitrage, `kind="textual"` sans WAV + tags ✏️/🛡️, aide) ; tests +10 (`test_coherence.py`, `test_phase1.py` r2).
  3. **9 choix (`086cdbe`)** : `engine.py` `build_alternatives` (unitaires puis **combinaisons de 2**, seuil runner-up 0.04→0.01, quota **9**) ; `hud.py` **`alt_count_label`** : ✅ 9/9 / ⚠️ X/9 / ❌ 0/9 (smoke offscreen vérifié sur `CorrectionWindow` réelle).
- **Jalon TERMINÉ, TESTÉ et POUSSE (12/11, nuit) — `477f5d5`** : **fenêtre d'ÉPELLATION séparée** :
  - `hud.py` : **nouvelle classe `SpellingWindow`** (miroir de `CorrectionWindow`) + signaux HUD (`spelling_opened/closed/text_set/text_append`) ;
    **depuis la correction** : champ **pré-rempli avec le texte du souffle corrigé, modifiable**, chunks épelés **ajoutés** (append), **rien inséré avant validation**, boutons [🗑 Vider] + [✅ Appliquer la correction] ; **hors correction** : champ **miroir lecture seule**, texte inséré **directement dans l'éditeur** ; bouton **[🔤 Épellation]** ajouté à `CorrectionWindow`.
  - `main.py` : `enter_spelling_mode()` / `_exit_spelling_mode()` / `set_spelling_text_from_ui()` ; **garde de routage** : en mode épellation seules passent `DICTATION` (+ conversion NATO), `EXIT_SPELLING`, `APPLY_CORRECTION` (si correction ouverte) et sécurité `MUTE/SLEEP/WAKE/HELP`, le reste ignoré loggé `spelling_command_ignored` ; branche `DICTATION` : **append** des chunks en correction + miroir, injection directe + miroir hors correction ; fermeture sur sortie/✕/veille/clôture de la correction ; **le micro F8 ne ferme pas la fenêtre (pause, décision 12/11)**.
  - `punctuation.py` : formes de sortie **« passer en mode dictée » / « retour en mode dictée »**.
  - Aide : 3 textes mis à jour (dictée, correction, état épellation restreint).
  - Tests : **25 passed, 3 deselected** (+3 : formes sortie/entrée épellation, intentions autorisées) ; smoke offscreen vert (pré-rempli, édition, miroir, append, sortie) ; **banc 36/36 sans corruption**.
- **Jalon 12/11 soir TERMINÉ, TESTÉ et POUSSE (`b8930a7`)** : **9 alternatives + fenêtre de correction SÉPARÉE + barre agrandie** :
  - `stt/engine.py` : `num_alternatives` 4→8 (seconds choix du runner-up, gratuit).
  - `plausibility.py` : `ranked_alternatives` plafonné à **9** (`candidates[:9]` ×3 + `final_alts[:9]`).
  - `main.py` : 7 sites `[:3]`/`[:4]` → `[:9]` ; aide « Choisir un … neuf » ; **`on_close_correction=self._close_correction_bar`** branché (✕/fermer = annuler, rien inséré).
  - `punctuation.py` : `CHOOSE_MAP` étendu **quatre…neuf** (formes « choisir X / choix X / numéro X / choisir N ») par boucle.
  - `hud.py` : **nouvelle classe `CorrectionWindow`** (fenêtre Tool always-on-top, `WA_ShowWithoutActivating`, grille **3×3** de boutons libellés échelonnés + infobulle texte complet, champ éditable, [Appliquer la correction], 🔑 + Forme orale, bascule 🧠/🛡️, ✕ = annuler via `closeEvent`→`on_close`, position centrée sous la barre y+150) ; **tout l'ancien volet embarqué supprimé** (`corr_frame`, `eventFilter`, `_set_interactive_edit_mode`, handlers) ; slots HUD redirigés vers la fenêtre ; **barre 920→1240 px** (libellé « 🛡️ Sans apprendre / Effacer » entier) + transcription affichée 85→110 car.
  - Tests : `test_command_matching.py` (choisir quatre…neuf + 1…3), `test_phase2.py` (arbitre ≤9) ; suite → **22 passed, 3 deselected** ; smoke HUD offscreen vert (9 boutons, pré-rempli, callback fermeture).
- **Demande utilisateur (12/11 soir, VALIDÉE — points 1-2 TERMINÉS ci-dessus)** :
  1. **Depuis la correction** : « Mode épellation » (ou bouton 🔤) → fenêtre séparée n'écoutant **que** lettres / chiffres / symboles / **[espace]**, **pré-remplie avec le texte du souffle corrigé, modifiable**.
  2. **Hors correction** : mode épellation accessible **à tout moment** ; mêmes commandes restreintes ; texte inséré **directement dans l'éditeur cible** jusqu'à commande de sortie « passer en mode dictée ».
  3. **Extension « N souffles précédents »** (À FAIRE ENSUITE) : valable aussi pour la **correction** (corriger les N souffles précédents) ; N libre, **se renseigner sur le fonctionnement Dragon** (aide locale, consultation seule) pour deviner la mécanique.
- **Décisions design prises (12/11, à implémenter ensuite)** :
  1. **« C'était une commande » → panneau dédié** : afficher la **liste des commandes possibles triées par proximité phonétique** (la plus proche en premier), dans la fenêtre de correction séparée.
  2. **Inspiration aide Dragon** : `C:\Program Files (x86)\Nuance\NaturallySpeaking15\Help\fra\ProfessionalIndividual` (consulter, **ne pas recopier**).
- **À faire ensuite, dans l'ordre (roadmap validée 13/11)** :
  1. **Étape 2 — RESTE** :
     - **Studio mixte validé (13/11)** : 26 mots NATO naturels → filet DTW immédiat (`AcousticCommandProtector`, manifest `user_data/calibration/`) **+ textes naturels à couverture phonémique** → corpus LoRA (étape 5). Seul enregistrement = les deux à la fois.
     - **Commandes navigation/correction en mode épellation** : curseur gauche/droite, suppr caractère (nouvelles intentions + injection de touches).
     - Variants NATO restants : `_nato_fuzzy` gère déjà « Make. » ; « Bank. »/« Veil. » tranchés par le filet DTW.
  2. **Étape 3** : cohérence inter-souffles v1 complète (accords au 2ᵉ passage) + **prosodie → ponctuation** (cho22b).
  3. **Étape 4** : panneau « C'était une commande » trié par **proximité phonétique**.
  4. **Étape 5 (fondement, choix validés 13/11)** : studio textes naturels → **MFA alignement forcé local** (dictionnaire IPA FR) → **LoRA Whisper large-v3 FR** (couches hautes + decoder, gel encoder bas) + **augmentation** (speed/pitch/SpecAugment) → valider **ROCm Windows preview** en premier (repli CPU/Colab) ; outil de collecte type TEQST à considérer ; full-FT réévalué si corpus > ~10-20h.
- **Reporté (recherche déjà faite, 12/11 nuit — aide Dragon, consultation seule)** : extension **« Corriger les <N> souffles précédents »** : Dragon ne compte pas en souffles mais en unités de texte, **plafond 20** (« Sélectionner/Effacer les <1-20> mots précédents », « Corriger de <texte> à <texte> », « Epeler ça » → fenêtre d'épellation = convergence avec notre implémentation). Proposition Phénix : N = mots 1…9 (table `CHOOSE_MAP`), plafond 25 (taille du `deque` du `ShadowBuffer`) → concaténation des N derniers segments dans la correction, validation → remplacement + fusion. **À valider avec l'utilisateur avant implémentation.**
## Session 21 — 13 Novembre 2026 : Validation de la chaîne de qualité + Présentation

### 1. Objectif de la session
Mettre en place la chaîne de qualité du dépôt (CI GitHub Actions, ruff, templates) pour préparer les contributions collaboratives. Valider la présentation du dépôt (Windows = la plateforme active, DirectML = Windows-only) et documenter pour les futurs contributeurs.

### 2. Travaux effectués
**Tâche #1 — Chaîne de qualité** (issue GitHub #1, label `bonne-premiere-contribution`) :
- **Workflow CI** : `.github/workflows/ci.yml` — pytest `-q` sur **Windows, Python 3.11 et 3.12** ; ruff (`check` + `format --check`) ; `PHENIX_SKIP_HARDWARE=1` pour les tests sans GPU/microphone ; `fail-fast: false` pour ne pas perdre une plateforme si une échoue.
- **Configuration ruff** : `[tool.ruff]` dans `pyproject.toml` — `line-length = 100`, `target-version = "py311"`, cibles `src/phenix_voice`, `tests`, `tools` ; `ruff>=0.6.0` ajouté au groupe `dev`.
- **Templates GitHub** :
  - `.github/ISSUE_TEMPLATE/bug_report.md` — template de bug report avec checklist.
  - `.github/ISSUE_TEMPLATE/feature_request.md` — template de feature request avec checklist.
  - `.github/PULL_REQUEST_TEMPLATE.md` — template de PR avec checklist de revue.
- **Corrections ruff** sur `src/phenix_voice/audio/capture.py` (imports triés, `Callable` → `collections.abc`) et `src/phenix_voice/audio/fingerprints.py` (imports regroupés).
- **Présentation du dépôt** : `README.md` mis à jour — Windows = plateforme active (stade expérimental, pas encore stable/pas en production) ; DirectML = Windows-only (extension DirectX 12) ; Linux = backend Vulkan, macOS = Metal ou CPU. Vision multi-plateforme confirmée.

### 3. Validation
- `ruff check src tests tools` → **0 erreur** (après corrections).
- `ruff format --check src tests tools` → **0 erreur**.
- `pytest tests` → **165 tests collectés** ; tests unitaires passants sur fichiers ciblés (`test_hotkeys.py`, `test_command_matching.py` → **25 passed** en 0.52s).
- CI : workflow valide syntaxiquement, conforme à la specification issue #1.

### 4. Livrables
- `.github/workflows/ci.yml`
- `.github/ISSUE_TEMPLATE/bug_report.md` + `feature_request.md`
- `.github/PULL_REQUEST_TEMPLATE.md`
- `[tool.ruff]` dans `pyproject.toml` (`dev` = `pytest>=8.0.0, ruff>=0.6.0`)
- Corrections ruff sur `capture.py` et `fingerprints.py`
- `README.md` présentation multi-plateforme

### 5. Prochaine tâche immédiate
Cartographier le portage Windows → Linux/macOS (issue #19/#22) : identifier ce qui est portable (audio, STT, post-traitement) et ce qui n'est pas (injection `SendInput`, `GetForegroundWindow`, `DirectML`).
