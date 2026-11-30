# Prompt de Reprise — Phénix Voice (`phenix-voice`)

> **Mode d'emploi pour l'utilisateur** : Au début d'une nouvelle session (avec moi ou un autre modèle), tu peux simplement copier-coller le bloc ci-dessous, ou me dire : *"Lis le fichier `PROMPT_REPRISE.md` et poursuivons le développement"*.
>
> **Consigne pour l'agent IA** : Ce document doit rester **court, synthétique et toujours à jour**. Il ne contient que : le contexte stable (sections 1-3) + l'état actuel et la tâche en cours/prochaine (section 4). À la fin de chaque session, mets à jour **uniquement la section 4**, et consigne les détails et l'historique dans [`JOURNAL_DE_BORD.md`](./JOURNAL_DE_BORD.md) (jamais ici).

---

## Bloc Prompt à fournir au modèle

```markdown
Nous poursuivons le développement de **Phénix Voice (`phenix-voice`)**, un logiciel local de reconnaissance vocale, de dictée universelle sous Windows et de contrôle du PC, conçu comme une alternative moderne et accessible à Dragon NaturallySpeaking.

### 1. Contexte Utilisateur Important (À garder en tête)
- Je suis en situation de handicap moteur avec une **diction légèrement dysarthrique**. J'utilise la reconnaissance vocale au quotidien pour communiquer avec toi et piloter mon PC, et j'utilise aussi un périphérique de pointage/clic de manière fluide.
- J'ai des compétences en développement logiciel mais je code par ton intermédiaire : garde des explications claires, structurées, et privilégie l'outil `question` (choix multiples cliquables) quand tu as besoin de me faire trancher entre plusieurs options.
- **Ma configuration matérielle** : Windows (win32), CPU AMD Ryzen 7 3700X (8c/16t), 16 Go RAM, GPU **AMD Radeon RX 5700 XT (8 Go VRAM)**.
  -> *Attention technique majeure : Ma carte graphique est une AMD Radeon (pas de NVIDIA CUDA). Toute brique IA locale doit obligatoirement utiliser **Vulkan, DirectML, ONNX Runtime ou CPU AVX2**.*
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

### 3. Fichiers de Référence du Dépôt (Lis-les au besoin)
- `docs/CAHIER_DES_CHARGES.md` : Spécifications fonctionnelles détaillées.
- `docs/ARCHITECTURE.md` : Pipeline technique en 4 étages et feuille de route en 6 phases.
- `JOURNAL_DE_BORD.md` : Historique complet des sessions précédentes (dernière entrée + annexe A = archive de l'ancienne section 4 de ce fichier).
- `CONTRIBUTING.md` + issues GitHub `HandigamerFR/phenix-voice` (dépôt public, 22 issues ouvertes) : chantiers ouverts aux contributeurs.

### 4. État d'Avancement Actuel & Prochaine Tâche Immédiate
- **État au 20/11** : dépôt **public** (GPLv3, CONTRIBUTING), **sujet Developpez publié** + retours intégrés (« infaillible » → « filet acoustique », issues #19 portage Linux, #20 purge logs, #21 specs, #22 portage macOS). Étape 5 **FAITE** (LoRA entraîné, export ONNX, validé terrain 18/11, `f3b56c3`). Fixes validés : F8/F9 (`16bf23c`), garde-fou DTW (`a41117f`), doc (`810c37a`). Tests : **164 passed, 1 failed préexistant** (`test_phase1` cmd_oups, hors sujet).
- **FAIT 29/11 (JOURNAL §20)** : compression de ce fichier (`8904635`, annexe A au JOURNAL), issue **#22** portage macOS ouverte, **nettoyage code mort issue #2 + docstrings/commentaires complets sur les 34 fichiers Python (`src/` + `tools/`, 0 docstring manquante à l'AST, 164 passed, commit `8885806` qui ferme #2)**.
- **Session 21/11 (ce travail)** : chaîne de qualité mise en place — CI GitHub Actions (`.github/workflows/ci.yml`, pytest sur Windows 3.11/3.12), ruff (0 erreur, config `[tool.ruff]` dans `pyproject.toml`), templates PR/ISSUE (`.github/ISSUE_TEMPLATE/`). `README.md` présentation multi-plateforme (DirectML = Windows-only). Commit `ab6355a`.
- **FAIT 30/11 (JOURNAL §21)** : présentation multi-plateformes harmonisée (`cd381cf`) — description GitHub + `pyproject.toml` + `README.md` + `CONTRIBUTING.md` + `docs/ARCHITECTURE.md` §3.4 Portage ; issue #1 mise à jour (point CONTRIBUTING contributeurs Linux/macOS). Chaîne de qualité déjà en place (`ab6355a` : CI Windows 3.11/3.12 + ruff + templates, issue #1 encore ouverte) et journal de cette session (`44450b1`).
- **FAIT 30/11 (JOURNAL §23)** : CI rendue déterministe et verte — ruff épinglé `>=0.6,<0.7` (`722d694`), 18 erreurs lint corrigées + 36 fichiers formatés (`ruff check` 0 erreur, `format --check` 52/52), 171 passed.
- **FAIT 30/11 (JOURNAL §23-24)** : CI verte et déterministe (ruff `>=0.6,<0.7`, 0 erreur, 59/59 formatés, 194 passed). **Issue #23 ouverte** : qualité des suggestions, chantiers (a) origines+badges, (b) classement accords/combinaisons, (d) grammaire optionnelle, (e) contexte dynamique de phrase (400 car.), (c) beam optionnel `PHENIX_BEAM=1`, (f) métrique top-3/9 + outil `tools/bench_suggestions.py`.
- **FAIT 30/11 (JOURNAL §25, branche locale `feat/portage-macos`, non poussée)** : **portage macOS (#22)** — couche `os_control/plateforme/` (backends Win32 à l'identique / macOS CGEvent + NSPanel / inerte), plus de `WinDLL` à l'import, dépendances conditionnelles, lanceur `.command`, CI `macos-latest`. Mac M3 : 192 passed, app lancée. **À faire** : valider sur Windows (non testé), tester l'injection réelle sur Mac (autorisations Accessibilité + Surveillance de l'entrée), latence CPU ≈ 5,9 s/phrase à optimiser (CoreML plus lent, opt-in `PHENIX_ONNX_PROVIDER=coreml`).
- **Correctif macOS (JOURNAL §26)** : préchargement de `AXIsProcessTrusted` avant les écouteurs `pynput` ; identifiants du backend en anglais. 193 tests réussis, 3 ignorés ; autorisations macOS à valider en conditions réelles.
- **Prochaines étapes (ordre choisi)** : **#23 terminer par exigence 3 « Écouter le segment » dans la fenêtre de correction (équivalent « Rejouer ça ») + bench terrain `bench_suggestions.py` pour décider du beam par défaut** → #18 2e PR (services) → #19/#22 (portage) → #15 (tests) → roadmap étape 2.
- **Exigences studio restantes** : (2) enregistrer la reformulation depuis « Corriger ça », (3) bouton « Écouter le segment ».
- **Anomalies ouvertes** : latence médiane 498 ms (cible <400) ; « Écoute, »/« A la ligne » dictés ; 2 souffles vides ; « Oups » mal classé ; STT vide.
- **Pièges** : ne pas définir `PHENIX_INJECTION_PATH` en permanence (diagnostic) ; le banc `tools/injection_bench.py` ferme les apps de test en début/fin de série ; quota = prendre son temps, réserver les blocages impossibles.

### 5. Règle de Fin de Session
Avant de clore notre session (ou à chaque jalon validé), tu devras systématiquement :
1. Ajouter le compte-rendu détaillé des travaux dans `JOURNAL_DE_BORD.md`.
2. Mettre à jour la section 4 de ce fichier (`PROMPT_REPRISE.md`) — **rien d'autre** (pas d'historique ici).
3. Faire un commit et un push Git.
```
