# Phénix Voice (`phenix-voice`) 🔥🎙️

**Phénix Voice** est une solution moderne de reconnaissance vocale, de dictée universelle et de contrôle du PC **100 % locale**, pensée pour s'adapter aux voix atypiques ou dysarthriques et remplacer avantageusement *Dragon NaturallySpeaking*. Fonctionne **pour l'instant sous Windows** ; le projet vise le portage **Linux et macOS**.

> **Vue d'ensemble** : Le projet est **actuellement développé et testé uniquement sur Windows** (architecture win32, `SendInput`, `UI Automation`). Windows est la plateforme qui a commencé, mais elle n'est pas encore stable ni en production.
>
> > **Note technique** : `DirectML` est une extension de DirectX 12, donc **exclusif à Windows**. Sur Linux, ONNX Runtime utilise le backend **Vulkan** ; sur macOS, il utilise **Metal** (Apple Silicon) ou CPU. La migration vers ces backends est un chantier planifié.
>
> - **Windows** : le seul support actif, en développement (stade expérimental).
> - **Linux / macOS** : cibles futures. Les briques IA (ONNX Runtime) sont déjà agnostiques, mais les couches système (capture audio, contrôle fenêtre, injection clavier) doivent être réécrites pour chaque plate-forme.
> - **Objectif** : une unique base de code, trois plateformes, un parcours utilisateur identique.

> **Statut** : en développement actif. La phase « dictée + commandes + épellation »
> est fonctionnelle et testée en conditions réelles ; **pour l'instant sous Windows**,
> avec l'objectif de rendre l'application disponible aussi sous **Linux et macOS**
> (voir [`docs/ARCHITECTURE.md`](./docs/ARCHITECTURE.md), section « Portage »). Le projet recherche des
> contributeurs — voir [CONTRIBUTING.md](./CONTRIBUTING.md).
>
> **Transparence** : le code a été écrit **intégralement par une IA** — je ne
> programme pas en Python aujourd'hui. J'ai toutefois été **formé au
> développement il y a une dizaine d'années** : cette base me permet de
> **superviser** le projet (cadrer l'architecture, relire la logique, valider
> les comportements en conditions réelles), sans rédiger le code ligne à
> ligne. L'ensemble est estimé à **moins de 25 % terminé** : audit,
> architecture et optimisations restent à faire, d'où l'appel à contributeurs.

## Pourquoi Phénix Voice ?

1. **Adapté à la dysarthrie et aux voix atypiques** :
   - Apprentissage souple par étalonnage guidé (phonèmes, syllabes, mots, phrases) avec validation utilisateur.
   - Dictionnaire de règles déterministes prioritaires (*« Si tu entends A, écris B »*).
   - **Protection stricte contre la dérive du profil vocal** : séparation entre *« Corriger + Apprendre »* (erreur du logiciel) et *« Corriger SANS apprendre / Oups »* (bafouillage ou fatigue passagère de l'utilisateur), complétée par des snapshots automatiques du profil (`user_data/snapshots/` ; la commande de restauration reste à exposer, issue #4).
   - **Commandes vitales protégées contre la dérive** : les commandes de correction elles-mêmes sont personnalisables et protégées par reconnaissance d'empreinte acoustique directe (un filet acoustique, pas une garantie absolue — la détection dépend aussi du micro et du bruit).

2. **Dictée universelle (« Zéro Boîte de Dictée »)** :
   - Injection directe du texte dans 100 % des fenêtres Windows (navigateurs, applications Electron, terminaux, messageries web) grâce à un tampon mémoire synchronisé (*Shadow Buffer*) permettant de sélectionner et corriger à la voix ou à la souris directement sur place.

3. **100 % Local & Multi-GPU (AMD, Intel, NVIDIA)** :
   - Conçu pour tourner rapidement (< 500 ms) sur des configurations de milieu de gamme sans nécessiter de carte NVIDIA (support natif **Vulkan / DirectML / ONNX** pour les GPU AMD Radeon et Intel).

## Configuration & Périmètre

| Usage | RAM | VRAM / GPU | État |
| :--- | :--- | :--- | :--- |
| Configuration testée (auteur) | 16 Go | AMD RX 5700 XT 8 Go, DirectML | fonctionnelle (dictée, commandes, LoRA local) |
| Configuration minimale | **non vérifiée** | **non vérifiée** | pas de chiffre garanti |
| Portable 4-8 Go | non testé | non testé | Unknown — nécessite un retour terrain |
| Mobile | — | — | hors sujet (pas de portage prévu) |

Le modèle Whisper large-v3-turbo FP16 occupe environ 1,5 Go sur disque. Des modèles plus petits (`whisper-small`/turbo) sont envisageables pour les machines modestes, **non benchmarkés** ici. Benchmark reproductible : `python tools\bench_hw.py --segments 8` → `logs\bench_hw.json` + `.md` (latence uniquement ; VRAM/RAM non mesurées, voir `tools\lora_bench.py` pour le banc ROCm).

## Journaux & Confidentialité

Tout reste **sur la machine**, aucun réseau. En développement, Phénix conserve :

- `logs\dictation_debug.jsonl`, `logs\session_trace.jsonl` : texte dicté, hypothèses, intentions ;
- `logs\injection_trace.jsonl` : actions et fenêtre cible ;
- `user_data\session_audio\seg_*.wav` : audio de chaque souffle (rotation par nombre).

Pour un usage grand public, définir `PHENIX_PRIVATE=1` avant le lancement : **seules les erreurs** sont journalisées, aucun texte ni audio de dictée n'est conservé. Purge manuelle : `python tools\purge_logs.py` (simulation) puis `--apply` (suppression réelle, WAV en premier).

---

## Documentation du Projet

| Fichier | Rôle |
| :--- | :--- |
| [`PROMPT_REPRISE.md`](./PROMPT_REPRISE.md) | **Prompt de reprise concis** à fournir à un agent IA au début d'une nouvelle session pour reprendre le développement immédiatement. |
| [`JOURNAL_DE_BORD.md`](./JOURNAL_DE_BORD.md) | **Journal de développement exhaustif** consigné session après session (historique, décisions, avancement). |
| [`docs/CAHIER_DES_CHARGES.md`](./docs/CAHIER_DES_CHARGES.md) | Expression complète des besoins fonctionnels et ergonomiques (5 modules). |
| [`docs/ARCHITECTURE.md`](./docs/ARCHITECTURE.md) | Architecture technique (pipeline en 4 étages, stack multi-GPU) et feuille de route en 6 phases. |
| [`AGENTS.md`](./AGENTS.md) | Instructions automatiques pour les agents de code (OpenCode, etc.). |
| [`CONTRIBUTING.md`](./CONTRIBUTING.md) | Guide du contributeur : mise en place, tests, conventions de code. |
| [`LICENSE`](./LICENSE) | Licence GNU GPL v3. |

---

## Feuille de Route (Synthèse)

- [x] **Phase 0** : Cadrage des besoins, architecture, journal de bord, prompt de reprise et création du dépôt GitHub.
- [x] **Phase 1** : Socle Audio, Accélération GPU AMD (Vulkan/DirectML) & Dictée Universelle de base (POC sans boîte de dictée).
- [x] **Phase 2** : *Shadow Buffer* & Interface de Correction Anti-Dérive (Voix + Souris, *Apprendre* vs *Oups*, empreintes acoustiques des commandes).
- [x] **Phase 3** : Adaptation Immédiate (Dictionnaire de règles *« A -> B »*, vocabulaire personnel & importateur moderne de mails/documents).
- [x] **Phase 4** : Studio d'Étalonnage Dysarthrie & Fine-Tuning Local (*LoRA* + *Snapshots* de profil + profils de fatigue).
- [x] **Phase 5** : Contrôle de Windows, Souris & Macros vocales (en cours de consolidation : entraînement LoRA + export ONNX validés).
- [ ] **Phase 6** : Expérience Multi-Utilisateurs, Auto-calibration matérielle & Installeur Windows.

Le détail session par session est dans [`JOURNAL_DE_BORD.md`](./JOURNAL_DE_BORD.md).

---

## Licence

Distribué sous **[GPL-3.0-only](./LICENSE)**.

Seule exception : `src/phenix_voice/resources/lexique_accords.tsv`, dérivé du
**Lexique 383** sous licence **CC BY-SA 4.0**
([`src/phenix_voice/resources/LICENSE-CC-BY-SA-4.0.txt`](./src/phenix_voice/resources/LICENSE-CC-BY-SA-4.0.txt)).

## Contribuer

Le projet recherche des co-développeurs — voir **[CONTRIBUTING.md](./CONTRIBUTING.md)**
(mise en place, tests, conventions). Les issues étiquetées
`bonne-premiere-contribution` sont un bon point de départ.
