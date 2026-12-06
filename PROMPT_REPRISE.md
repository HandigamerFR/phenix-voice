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
- **État** (06/12) : deux blocages UIA corrigés — lecture superficielle pendant la dictée, puis tous les appels UIA exécutés dans un thread daemon borné (0,4 s dictée / 1 s correction) avec repli sur le ShadowBuffer pour garder le contexte d'accord ; watchdog à 20 s qui rend la main à l'interface ; journalisation `stt_stage` pour localiser tout blocage futur. Mémoire de contexte RAM (`ContextMemory` + `french_typography.py`) : pluriel (y compris `-x/-aux/-eaux`), genre, casse attendue, élision, `@`, guillemets, `: ; ! ?`, `%`, `€`, unités et ordinaux transmis au prompt/typographie, sans lecture d'écran. **Suite complète 300 passed, 0 failed**. Issues #28-#35 ouvertes pour les contributeurs ; #19/#22 (portage) restent ouvertes avec un repère de démarrage. Dépôt public GPLv3 ; dictée + commandes + épellation + correction anti-dérive fonctionnelles. Pipeline Whisper ONNX/DirectML, LoRA local, contrôleur découpé en services, score contextuel des suggestions (Grammalecte + UIA + vocabulaire personnel + bigrammes locaux), **choix direct sécurisé** (marge 0,12 ; mots-outils/casse/e-mails protégés), filtre des hallucinations « Sous-titrage Radio-Canada », **moteur d'homophones local** (corpus MFA, badge H) et « Corriger le mot X » phonétique. Correction : un seul [Appliquer], bouton **✗ Refuser** par correctif grammatical, focus toujours restauré vers le document. Rien n'est fermé avant test terrain.
- **Prochaines étapes** : (1) **tests terrain prioritaires** : redémarrer l'app et vérifier que la transcription revient bien à « en écoute » (plus de blocage GPU) ; puis clic unique, refus grammaire sans réouverture, lecture du texte tapé et homophones ; (2) si UIA reste muet sur Chromium, envisager le repli presse-papier à l'ouverture de la correction ; (3) #19/#22 portage non prioritaire ; (4) roadmap étape 2 et exigence 2.
- **Pièges** : ne jamais définir `PHENIX_INJECTION_PATH` en permanence (diagnostic seulement) ; `tools/injection_bench.py` ferme les applications de test en début/fin de série ; tests ciblés à chaque modification, suite complète seulement aux jalons ; ne pas entraîner sur le texte dicté brut (validations explicites seulement).

### 5. Règle de Fin de Session
Avant de clore notre session (ou à chaque jalon validé), tu devras systématiquement :
1. Ajouter le compte-rendu détaillé des travaux dans `JOURNAL_DE_BORD.md`.
2. Mettre à jour la section 4 de ce fichier (`PROMPT_REPRISE.md`) — **rien d'autre** (pas d'historique ici).
3. Faire un commit et un push Git.
```
