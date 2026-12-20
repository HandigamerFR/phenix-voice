# Prompt de Reprise — Phénix Voice (`phenix-voice`)

> **Mode d'emploi pour l'utilisateur** : Au début d'une nouvelle session (avec moi ou un autre modèle), tu peux simplement copier-coller le bloc ci-dessous, ou me dire : *"Lis le fichier `PROMPT_REPRISE.md` et poursuivons le développement"*.
>
> **Consigne pour l'agent IA** : Ce document doit rester **court, synthétique et toujours à jour**. Il ne contient que : le contexte stable (sections 1-3) + l'état actuel et les prochaines étapes (section 4). À la fin de chaque session, mets à jour **uniquement la section 4** ; consigne les détails et l'historique dans [`JOURNAL_DE_BORD.md`](./JOURNAL_DE_BORD.md) (jamais ici).

---

## Bloc Prompt à fournir au modèle

```markdown
Nous poursuivons le développement de **Phénix Voice (`phenix-voice`)**, un logiciel local de reconnaissance vocale, de dictée universelle sous Windows et de contrôle du PC, conçu comme une alternative moderne et accessible à Dragon NaturallySpeaking.

### 1. Contexte Utilisateur Important (À garder en tête)
- Je suis en situation de handicap moteur avec une **diction légèrement dysarthrique**. J'utilise la reconnaissance vocale au quotidien pour communiquer avec toi et piloter mon PC, et j'utilise aussi un périphérique de pointage/clic de manière fluide.
- J'ai des compétences en développement logiciel mais je code par ton intermédiaire : garde des explications claires, structurées, et privilégie l'outil `question` (choix multiples cliquables) quand tu as besoin de me faire trancher entre plusieurs options.
- **Ma configuration matérielle** : Windows (win32), CPU AMD Ryzen 7 3700X (8c/16t), 16 Go RAM, GPU **AMD Radeon RX 5700 XT (8 Go VRAM)**.
  -> *Attention technique majeure : Ma carte graphique est une AMD Radeon (pas de NVIDIA CUDA). Toute brique IA locale doit obligatoirement utiliser **Vulkan, DirectML, ONNX Runtime ou CPU AVX2**.*
- **Transparence** : code écrit à 100 % par IA, supervisé par un auteur formé au développement il y a une dizaine d'années ; projet estimé à **moins de 25 % terminé**, ouvert aux contributeurs.
- **Économie de tokens** : limite les appels d'outils (surtout navigateur/Browse) ; je dicte mes messages avec l'app et je publie moi-même sur les forums.

### 2. Les Piliers Fonctionnels du Projet
1. **Zéro Boîte de Dictée** : Écriture directe dans 100 % des fenêtres Windows (`Win32 SendInput` + *Shadow Buffer* en RAM + *UI Automation* pour sélectionner/corriger sur place).
2. **Anti-Dérive du Profil Vocal** :
   - Distinction stricte lors d'une correction entre **"Corriger & Apprendre"** (erreur du logiciel sur ma diction normale) et **"Corriger SANS apprendre / Oups"** (j'ai bafouillé/fourché, ne pas polluer mon modèle vocal) + Snapshots de restauration du profil.
   - Les commandes de correction elles-mêmes (*"Corriger ça"*, *"Oups"*, *"Au repos"*) doivent être personnalisables et protégées par **empreinte acoustique directe** (filet, pas garantie absolue) pour rester reconnues même en cas de dérive.
3. **Adaptation à la Dysarthrie** :
   - Studio d'étalonnage guidé (phonèmes, mots, phrases avec validation *"Ai-je prononcé normalement ?"*).
   - Dictionnaire déterministe prioritaire (*"Si tu entends A, écris B"*).
   - Fine-tuning léger local (*LoRA* via DirectML) + gestion de profils (ex: normal / fatigué).
4. **Vocabulaire Moderne & Contrôle Windows** : Importateur moderne d'e-mails/documents, contexte selon l'application active, clics/déplacements souris vocaux et macros.

### 3. Où Trouver les Détails (Lis-les au besoin)
- `docs/CAHIER_DES_CHARGES.md` : spécifications fonctionnelles détaillées.
- `docs/ARCHITECTURE.md` : pipeline en 4 étages, stack multi-GPU, section « Portage » (§3.4).
- `JOURNAL_DE_BORD.md` : historique complet des sessions (dernière entrée + annexe A).
- `CONTRIBUTING.md`, `AGENTS.md` et les issues GitHub `HandigamerFR/phenix-voice` (**2 ouvertes**) : chantiers et règles de contribution.

### 4. État Actuel & Prochaines Étapes
- **État** (19/12) : l'éditeur de vocabulaire affiche par défaut le **dictionnaire personnel** (`spoken_forms.json`), pas les tronçons de `learned_rules.json`. Les corrections n'enregistrent que le fragment réellement modifié ; les formes orales inexistantes (`Bergune`, `poin`, `Pouin`) sont refusées par `is_real_word()` ; seule `virgule → ,` reste dans le dictionnaire personnel. Base commune versionnée `resources/french_lexicon.txt` (61 090 mots, Lexique383 CC BY-SA 4.0) utilisée par le mode strict et `is_real_word()` — aucune donnée personnelle ni export Dragon. Issue #48 ouverte pour compiler cette base en SQLite (multilingue, requêtes). Banc d'hypothèses : `tests/fixtures/hypothesis_cases.json` (4 cas, WAV locaux, rejouables avec `tools/bench_suggestions.py --cases ... --beam`) ; cas signalés dans #39. Prototypes opt-in (non activés par défaut) : `PHENIX_PHONETIC_RESCORE=1` (prior de fréquence + candidats phonétiques, 2/4 cas du banc) et `PHENIX_CONSTRAIN_FRENCH=1` (décodage contraint au français : trie de tokens, mots hors langue bloqués à la source ; version corrigée après retour terrain du 19/12). Le dictionnaire MFA dérivé est nettoyé à la source (`tools/clean_mfa_dict.py` : 36 032 entrées étrangères/noms propres retirées) et les formes générées par l'expansion morphologique sont filtrées par `is_real_word()`. **Suite complète mode CI : 361 passés, 3 skippés ; ruff vert.** Rien n'est fermé avant test terrain.
- **Prochaines étapes** : (1) **test terrain** : redire « diverses » et « parenthèse fermante », vérifier le classement des hypothèses avec le banc ; (2) #39/#42 : hypothèses contextuelles et alignement mot/audio ; (3) #48 : compilation SQLite ; (4) #19/#22 portage non prioritaire.
- **Pièges** : ne jamais définir `PHENIX_INJECTION_PATH` en permanence (diagnostic seulement) ; `tools/injection_bench.py` ferme les applications de test ; ne pas entraîner sur le texte dicté brut (validations explicites seulement) ; ne pas publier `user_data/` ni l'extrait Dragon ; `--strict-dict` reste opt-in.

### 5. Règle de Fin de Session
Avant de clore notre session (ou à chaque jalon validé), tu devras systématiquement :
1. Ajouter le compte-rendu détaillé des travaux dans `JOURNAL_DE_BORD.md`.
2. Mettre à jour la section 4 de ce fichier (`PROMPT_REPRISE.md`) — **rien d'autre** (pas d'historique ici).
3. Faire un commit et un push Git.
```
