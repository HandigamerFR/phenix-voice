"""Point d'entrée principal de Phénix Voice (Phase 2 : Arbitre de Plausibilité, Shadow Buffer,
Correction Anti-Dérive & Contrôle Micro 3 États sans conflit avec Dragon).
"""

from __future__ import annotations

import argparse
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import queue
import sys
import threading
import time
import traceback
from typing import Any
import numpy as np
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from phenix_voice.profile.snapshot import (
    InjectionTraceLogger,
    ProfileSnapshotManager,
    SessionTraceLogger,
)

from phenix_voice.audio.capture import MicrophoneCapture
from phenix_voice.audio.fingerprints import AcousticCommandProtector
from phenix_voice.audio.vad import BreathSegmenter
from phenix_voice.os_control.hotkeys import GlobalInputMonitor
from phenix_voice.os_control.shadow_buffer import ShadowBuffer
from phenix_voice.os_control.target_reader import build_target_reader
from phenix_voice.postprocess.coherence import (
    adapt_typography_to_target,
    build_contextual_prompt,
)
from phenix_voice.postprocess.context_memory import ContextMemory
from phenix_voice.postprocess.plausibility import PlausibilityArbitrator
from phenix_voice.postprocess.phonetic_candidates import (
    phonetic_candidates,
    rescore_phonetic,
)
from phenix_voice.postprocess.agreement import merge_agreement_alternatives
from phenix_voice.postprocess.grammar import build_grammar_checker
from phenix_voice.postprocess.hallucination import (
    filter_hallucinations,
    is_hallucination,
)
from phenix_voice.postprocess.homophones import merge_homophone_alternatives
from phenix_voice.postprocess.language_model import (
    LocalLanguageModel,
    validated_sentences,
)
from phenix_voice.postprocess.lexical_filter import (
    filter_alternatives,
    load_personal_vocabulary,
)
from phenix_voice.postprocess.suggestion_origins import (
    classify_alternatives,
    sort_by_origin,
)
from phenix_voice.postprocess.suggestion_metrics import exclude_seen
from phenix_voice.postprocess.strict_lexicon import missing_words, repair_text
from phenix_voice.postprocess.suggestion_scorer import (
    choose_best_text,
    load_choice_frequencies,
    rank_alternatives,
)
from phenix_voice.postprocess.punctuation import (
    HybridPunctuationProcessor,
    SpellingCasingState,
    VoiceIntentType,
    spelling_casing_command,
    spelling_from_result,
    text_to_nato_spelling,
)
from phenix_voice.stt.engine import WhisperDirectMLEngine
from phenix_voice.services.correction import CorrectionMixin
from phenix_voice.services.mic_state import MicStateMixin
from phenix_voice.ui.hud import MicState, PhenixHUD


# En mode épellation, la fenêtre n'écoute QUE les lettres / chiffres / symboles /
# espace (DICTATION convertie en alphabet radio) + la commande de sortie, la
# validation d'une correction ouverte, et les commandes de sécurité (micro, veille,
# aide). Toute autre commande est ignorée et journalisée (« spelling_command_ignored »).
SPELLING_ALLOWED_INTENTS: set[VoiceIntentType] = {
    VoiceIntentType.DICTATION,
    VoiceIntentType.EXIT_SPELLING,
    VoiceIntentType.APPLY_CORRECTION,
    VoiceIntentType.MUTE_MIC,
    VoiceIntentType.SLEEP,
    VoiceIntentType.WAKE,
    VoiceIntentType.SHOW_HELP,
}

# Accusés de réception des commandes de casse en mode épellation (HUD).
_SPELLING_CASING_LABELS: dict[str, str] = {
    "upper_next": "[Casse : MAJUSCULE pour la prochaine lettre]",
    "lower_next": "[Casse : minuscule pour la prochaine lettre]",
    "upper_all": "[Casse : TOUT EN MAJUSCULES — « Fin majuscules » pour revenir]",
    "lower_all": "[Casse : tout en minuscules — « Fin minuscules » pour revenir]",
    "reset": "[Casse : normale]",
}


def spelling_with_acoustic_net(
    protector: AcousticCommandProtector,
    segment: np.ndarray,
    raw_text: str,
    alternatives: list[str] | None = None,
) -> tuple[str, str | None, tuple[str, float] | None]:
    """Souffle → texte épellé, avec FILET acoustique sur les 26 mots OTAN.

    Ordre de résolution en mode épellation :
    1. STT direct puis ses alternatives (« M. » parmi les hypothèses de « Make. ») ;
    2. filet acoustique : `protector.match_nato_letter` compare le segment aux
       mots OTAN enregistrés (studio mixte) quand le STT n'a rien compris ;
    3. rejet explicite — plus jamais de silence `dictation_empty`.

    Retourne `(texte, rejet, nato_hit)` :
    - `texte` non vide → lettre/symbole à insérer (`rejet` alors forcé à None) ;
    - `texte` vide + `rejet=None` → silence, rien à signaler ;
    - `texte` vide + `rejet=raw_text` → non reconnu : l'appelant l'AFFICHE ;
    - `nato_hit=(mot_otan, distance_dtw)` quand le filet acoustique a tranché.
    """
    spelled, rejected = spelling_from_result(raw_text, alternatives)
    if spelled:
        return spelled, None, None
    hit = protector.match_nato_letter(segment)
    if hit is not None:
        letter = text_to_nato_spelling(hit[0])
        if letter:
            return letter, None, hit
    return "", rejected, None


def insert_chunk_at_cursor(pending: str, chunk: str, cursor: int) -> tuple[str, int]:
    """Insère `chunk` dans `pending` à la position `curseur` (fonction pure).

    `_pending_correction_text` reste la SOURCE DE VÉRITÉ du texte en attente ;
    cette fonction ne fait que le reconstruire autour de la position de curseur
    lue côté UI (champ épellation si ouvert, sinon champ correction). Le curseur
    est rogné dans `[0, len(pending)]`.

    Retourne `(texte_reconstruit, position_du_curseur_après_insertion)` —
    testable sans instancier le contrôleur.
    """
    pos = max(0, min(cursor, len(pending)))
    return pending[:pos] + chunk + pending[pos:], pos + len(chunk)


def acoustic_match_for_mode(protector: Any, segment: np.ndarray, spelling_mode: bool) -> Any:
    """Désactive le filet de commandes en épellation (sinon « Alpha » devient « Effacer ça »)."""
    return None if spelling_mode else protector.match_command(segment)


class PhenixVoiceController(CorrectionMixin, MicStateMixin):
    """Orchestrateur temps réel :
    Capture Micro -> Silero VAD -> Whisper GPU AMD -> Arbitre de Plausibilité -> Shadow Buffer & HUD.
    """

    def __init__(
        self,
        model_repo: str = "onnx-community/whisper-large-v3-turbo",
        initial_prompt: str | None = None,
        start_sleeping: bool = False,
        start_muted: bool = False,
        strict_dictionary: bool = False,
    ) -> None:
        """Initialise l'état des modes (écoute/veille/muet, correction, épellation), les journaux, le HUD et les threads."""
        self.model_repo = model_repo
        self.initial_prompt = initial_prompt
        self.is_sleeping = start_sleeping
        self.is_muted = start_muted
        self._running = True

        # État du volet de correction Phase 2
        self._correction_open = False
        # Retour 08/12 : les corrections validées avec le système actuel ne
        # sont pas fiables pour un futur fine-tuning. On n'apprend QUE sur
        # activation explicite (bouton, ou PHENIX_LEARN_ON_CORRECTION=1).
        self._learn_on_correction = os.environ.get("PHENIX_LEARN_ON_CORRECTION", "0") == "1"
        self._help_visible = False
        self._pending_correction_text = ""
        self._pending_correction_count = 1  # souffles visés par une proposition grammaticale
        self._uia_correction_span = None  # plage UIA en cours de correction (« Corriger X »)
        self._shadow_correction = None  # repli « Corriger X » sur le texte dicté
        self._seen_alternatives: set[str] = set()  # évite de re-proposer la même hypothèse au redit
        self._rejected_grammar: set[str] = set()  # correctifs grammaticaux refusés (session)
        self._target_miss_logged = False  # une seule trace UIA manquée par session
        self.context_memory = ContextMemory()  # contexte inter-souffles en RAM (sans UIA bloquant)
        self._transcribing_since = 0.0  # horodatage du début de transcription (watchdog)
        self._last_stage = ""  # dernière étape atteinte, jointe au diagnostic de blocage
        self._watchdog = QTimer()
        self._watchdog.timeout.connect(self._check_transcription_watchdog)
        self._watchdog.start(2000)
        self._spelling_mode = False  # Mode épellation (alphabet radio international)
        self._spelling_casing = SpellingCasingState()  # casse « Majuscule / Tout en majuscules »
        self._spelling_from_correction = False  # fenêtre d'épellation ouverte depuis la correction
        self._correction_target_hwnd: int = (
            0  # fenêtre cible à restaurer avant injection de correction manuelle
        )
        # Cache de fenêtres rempli PAR LE THREAD GUI : le thread STT ne touche
        # jamais à `winId()` ni à `GetForegroundWindow()` (cause du blocage 06/12).
        self._own_hwnds: frozenset[int] = frozenset()
        self._foreground_hwnd = 0
        self._foreground_title = ""
        self._studio_window: Any = None  # Studio d'étalonnage ouvert depuis l'app
        self._vocabulary_window: Any = None  # Éditeur de vocabulaire local (issue #44)
        self._sleep_before_studio = False  # dictée en veille pendant l'étalonnage ?

        self._session_id = time.strftime("session_%Y%m%d_%H%M%S")
        self.trace_logger = SessionTraceLogger()
        self.injection_logger = InjectionTraceLogger(session_id=self._session_id)
        self.snapshot_manager = ProfileSnapshotManager()
        # Un seul thread pour le profil : snapshot puis sauvegarde, dans cet ordre
        # (garde-fou anti-dérive), sans geler le thread GUI (issue #12).
        self.profile_executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="PhenixProfile"
        )

        self.shadow_buffer = ShadowBuffer(action_logger=self.injection_logger.log_action)
        self.arbitrator = PlausibilityArbitrator(enable_strict_dictionary=strict_dictionary)
        # Lecture du texte cible (issue #25) : prototype, journalisé sans contenu.
        self.target_reader = build_target_reader()
        self._last_target_text = ""  # cache UIA du dernier souffle (une seule lecture par segment)
        # Contrôle grammatical inter-souffles : optionnel, jamais automatique (issue #23).
        self.grammar_checker = build_grammar_checker()
        # Modèle de langue local : base générale + affinage sur corrections validées.
        self.language_model = LocalLanguageModel()
        # Les phrases validées avec l'ancien système de correction sont mises
        # en quarantaine : on ne les réinjecte dans le modèle que sur décision
        # explicite, après amélioration du système de correction.
        if os.environ.get("PHENIX_USE_VALIDATED_CORRECTIONS", "0") == "1":
            self.language_model.seed(validated_sentences())
        self.processor = HybridPunctuationProcessor(enable_strict_dictionary=strict_dictionary)
        self.protector = AcousticCommandProtector()
        self.engine: WhisperDirectMLEngine | None = None

        self._segment_queue: queue.Queue[np.ndarray | None] = queue.Queue(maxsize=32)

        self.hud = PhenixHUD(
            on_toggle_mute=self.toggle_mute,
            on_toggle_sleep=self.toggle_sleep,
            on_open_correction=self.open_correction_for_last,
            on_oups_scratch=self.oups_scratch_without_learning,
            on_select_alternative=self.apply_correction_choice,
            on_toggle_learn_mode=self.toggle_correction_learn_mode,
            on_apply_manual_correction=self.apply_manual_correction,
            on_toggle_help=self.toggle_help,
            on_quit=self.shutdown,
            on_correction_text_changed=self.set_pending_correction_text,
            on_add_spoken_form=self.add_spoken_form_from_correction,
            # Fermeture de la fenêtre de correction (✕ ou titre) = annuler sans rien insérer
            on_close_correction=self._close_correction_bar,
            # Fenêtre d'épellation séparée (depuis la correction ou à tout moment)
            on_enter_spelling=self.enter_spelling_mode,
            on_spelling_text_changed=self.set_spelling_text_from_ui,
            on_close_spelling=self._exit_spelling_mode,
            # Clic diagnostique sur un champ/fenêtre (log distance 15/11)
            on_edit_field_clicked=self._on_edit_field_clicked,
            # Studio d'étalonnage ouvert depuis l'app (bouton 🎙️ + « Ouvrir le studio »)
            on_open_studio=self.open_calibration_studio,
            # « Écouter le segment » : rejoue l'audio du souffle en cours de correction
            on_replay_segment=self.replay_last_segment,
            # Correctifs grammaticaux : remplacer les souffles de la phrase sur validation
            on_apply_grammar=self.apply_grammar_replacement,
            # Bouton « ✗ Refuser » : la suggestion écartée ne rouvre pas la fenêtre.
            on_reject_grammar=self.reject_grammar_fix,
            # Éditeur de vocabulaire local (issue #44), sans dictée préalable
            on_open_vocabulary=self.open_vocabulary_editor,
        )
        # Premier remplissage du cache de fenêtres depuis le thread GUI.
        self._refresh_window_cache()

        self.segmenter = BreathSegmenter(on_speech_state_change=self._on_speech_state_change)
        self.capture = MicrophoneCapture(
            on_segment_ready=self._on_segment_ready,
            segmenter=self.segmenter,
        )
        self.input_monitor = GlobalInputMonitor(
            on_toggle_mute=self.toggle_mute,
            on_toggle_sleep=self.toggle_sleep,
            on_cursor_moved=self._on_cursor_moved,
            on_debug=self.injection_logger.log_action,
        )

        self._stt_thread = threading.Thread(
            target=self._stt_worker_loop, name="PhenixSTTWorker", daemon=True
        )

    def start(self) -> None:
        """Affiche le HUD, crée le snapshot de démarrage et lance le thread de transcription STT."""
        self.hud.show()
        self.hud.set_state(MicState.LOADING)
        self.injection_logger.log_action(
            "session_start",
            session_id=self._session_id,
            model_repo=self.model_repo,
            start_muted=self.is_muted,
            start_sleeping=self.is_sleeping,
            strict_dictionary=getattr(self.arbitrator, "enable_strict_dictionary", None),
        )
        # Point de restauration initial du profil (avant toute nouvelle session)
        try:
            self.snapshot_manager.create_snapshot("demarrage")
            self.injection_logger.log_action("snapshot_created", label="demarrage")
        except Exception as e:
            self.injection_logger.log_action("snapshot_failed", label="demarrage", error=repr(e))
        self._stt_thread.start()

    def _on_cursor_moved(self, source: str = "unknown", **details) -> None:
        """Réinitialise le contexte inter-souffles et la sélection active après un clic ou déplacement curseur."""
        self.processor.reset_context()
        self.shadow_buffer.clear_context()
        self.injection_logger.log_action("cursor_context_cleared", source=source, **details)

    def _on_edit_field_clicked(self, field: str, cursor: int) -> None:
        """Journalise le champ cliqué dans les fenêtres de correction/épellation et la position du curseur."""
        # Clic diagnostique (15/11) : journalise le widget visé (champ
        # épellation/correction, ou la fenêtre elle-même = clic raté sur un
        # label) + la position de curseur, pour confirmer à distance si la
        # cible est bien touchée.
        self.injection_logger.log_action("edit_field_clicked", field=field, cursor=cursor)

    def _on_segment_ready(self, segment: np.ndarray) -> None:
        """Enfile un segment de souffle complet dans `_segment_queue` pour le thread STT."""
        if not self._running or self.engine is None or self.is_muted:
            return
        try:
            self._segment_queue.put_nowait(segment)
        except queue.Full:
            pass

    # --- Studio d'étalonnage ouvert depuis l'application -------------------
    def open_calibration_studio(self) -> None:
        """Ouvre (ou ramène) le Studio d'étalonnage — bouton 🎙️ / « Ouvrir le studio ».

        La dictée passe en veille pendant l'étalonnage (deux flux micro sur le
        même device = la dictée écrirait ce que le Studio enregistre) et se
        réveille automatiquement à la fermeture du Studio.
        """
        from phenix_voice.ui.calibration_studio import CalibrationStudioWindow

        if self._studio_window is None:
            self._studio_window = CalibrationStudioWindow(on_close=self._on_studio_closed)
        studio = self._studio_window
        if studio.isVisible():
            studio.raise_()
            studio.activateWindow()
            return
        # (Ré)ouverture : reprendre au premier prompt non enregistré
        studio._load_prompt(studio._first_missing_index())
        self._sleep_before_studio = not self.is_sleeping and not self.is_muted
        if self._sleep_before_studio:
            self.toggle_sleep("studio")
        studio.show()
        studio.raise_()
        studio.activateWindow()
        self.injection_logger.log_action("studio_opened")

    def _on_studio_closed(self) -> None:
        """Fermeture du Studio : réveiller la dictée si on l'avait endormie."""
        self.injection_logger.log_action("studio_closed")
        if self._sleep_before_studio:
            self._sleep_before_studio = False
            if self.is_sleeping:
                self.toggle_sleep("studio_closed")

    # --- Éditeur de vocabulaire local (issue #44) --------------------------
    def open_vocabulary_editor(self, written: str = "", spoken: str = "") -> None:
        """Ouvre (ou ramène) l'éditeur local des formes orales / écrites.

        Accessible sans souffle récent : les deux champs sont modifiables, et
        une éventuelle dictée en cours n'est pas interrompue (la fenêtre
        n'active pas le focus à l'ouverture).
        """
        from phenix_voice.ui.vocabulary_editor import VocabularyEditorWindow

        if self._vocabulary_window is None:
            self._vocabulary_window = VocabularyEditorWindow(on_changed=self._on_vocabulary_changed)
        self._vocabulary_window.open_with(spoken=spoken, written=written)
        self.injection_logger.log_action("vocabulary_editor_opened")

    def _on_vocabulary_changed(self) -> None:
        """Après une écriture dans l'éditeur : recharger le dictionnaire en mémoire.

        Les caches de `load_personal_vocabulary()` et de `strict_lexicon` sont
        déjà invalidés par l'éditeur lui-même ; ici on remet à jour l'instance
        de `SpokenFormStore` utilisée par le post-processeur en cours.
        """
        store = getattr(self.processor, "spoken_forms", None)
        reload_store = getattr(store, "reload", None)
        if reload_store is not None:
            reload_store()
        self.injection_logger.log_action("vocabulary_changed")

    def toggle_help(self) -> None:
        """Affiche ou masque le panneau d'aide contextuelle « Que puis-je dire ? »."""
        self._help_visible = not self._help_visible
        self.hud.show_help(self._build_help_text(), self._help_visible)

    def _build_help_text(self) -> str:
        """Construit le texte HTML de l'aide adapté à l'état courant (correction, muet, veille, épellation, écoute)."""
        common = (
            "• <b>F8</b> ou <b>« Couper Phénix »</b> : allumer/couper totalement le micro<br>"
            "• <b>F9</b> : basculer Écoute active / Veille vocale<br>"
            "• <b>« Que puis-je dire ? »</b> : afficher/masquer cette aide"
        )
        spelling_note = (
            "• <b>« Mode épellation »</b> : ouvre la fenêtre d'épellation dédiée (alphabet radio : Alpha, Bravo, Charlie…, chiffres, accents, symboles, espace)<br>"
            "• <b>« Fin épellation »</b> / <b>« Passer en mode dictée »</b> : fermer la fenêtre et revenir à la dictée normale<br>"
        )
        if self._correction_open:
            mic_info = ""
            if self.is_muted:
                mic_info = "<br><i>Micro coupé pendant la correction — utilisez les boutons/souris pour corriger, puis réactivez avec <b>F8</b>.</i>"
            elif self.is_sleeping:
                mic_info = "<br><i>Veille vocale pendant la correction — dites <b>« Phénix écoute »</b> pour reprendre la voix, ou utilisez les boutons/souris.</i>"
            state = "<b>État : CORRECTION DU DERNIER SEGMENT</b>" + mic_info
            cmds = (
                "• <b>« Choisir un … neuf »</b> ou clic : propose l'alternative dans le champ de la fenêtre de correction — validez avec <b>« Valider la correction »</b> ou <b>[Appliquer la correction]</b> (rien n'est inséré avant)<br>"
                "• <b>Re-dicter la phrase</b> : propose une nouvelle correction dans le champ (PAS appliquée automatiquement)<br>"
                "• <b>« Valider la correction »</b> (ou bouton <b>[Appliquer la correction]</b>) : appliquer explicitement la correction<br>"
                "• <b>Modifier le texte dans le champ</b> puis <b>[Appliquer la correction]</b> : correction manuelle précise<br>"
                "• <b>« Mode épellation »</b> ou bouton <b>[🔤 Épellation]</b> : fenêtre d'épellation dédiée, pré-remplie avec le texte à corriger — épeler lettre par lettre (Alpha, Bravo…), le texte s'ajoute au champ puis vous validez<br>"
                "• <b>« Annuler sans apprendre »</b> ou bascule du bouton : passer en mode <b>SANS apprendre</b> (ne pollue pas le profil)<br>"
                "• <b>« Effacer ça »</b> : annuler le segment<br>"
                "• <b>« Phénix repos »</b> / <b>F9</b> ou <b>« Couper Phénix »</b> / <b>F8</b> : mettre en pause le micro sans fermer la correction<br>"
                + common
            )
        elif self.is_muted:
            state = "<b>État : MICRO COUPÉ (OFF)</b><br>Le micro n'écoute rien. Réactivez-le avec <b>F8</b> ou le bouton <b>[🔌 Micro ON/OFF (F8)]</b>."
            cmds = common
        elif self.is_sleeping:
            state = "<b>État : VEILLE VOCALE (« Phénix repos »)</b>"
            cmds = (
                "• <b>« Phénix écoute »</b> : reprendre la dictée<br>"
                "• <b>« Couper Phénix »</b> / <b>« Éteindre Phénix »</b> : couper totalement le micro<br>"
                + common
            )
        elif self._spelling_mode:
            state = "<b>État : MODE ÉPELLATION (fenêtre dédiée — lettres, chiffres, symboles, espace)</b>"
            cmds = (
                "• <b>Seules les commandes d'épellation et de sécurité sont écoutées</b> : les autres commandes sont ignorées tant que la fenêtre est ouverte (fermez-la pour tout faire)<br>"
                "• Dites <b>Alpha, Bravo, Charlie…</b> pour épeler des lettres (miroir dans la fenêtre, ou insertion directe dans l'éditeur hors correction)<br>"
                "• <b>« Chiffre un / Chiffre 5 »</b> : insérer le caractère numérique (1, 5…)<br>"
                "• <b>« En lettres un »</b> ou <b>« Mot un »</b> : insérer le mot littéral « un » (pas le chiffre)<br>"
                "• <b>Accents</b> : <b>« Echo accent aigu »</b> compose avec la dernière lettre (→ « é ») ; <b>« Charlie cédille »</b> (ou « accent cédille ») → « ç » ; <b>« accent grave »</b> seul → « è » (aussi circonflexe, tréma)<br>"
                "• <b>Casse</b> : <b>« Majuscule »</b> = prochaine lettre en majuscule, <b>« Tout en majuscules »</b> = toutes les suivantes, <b>« Fin majuscules »</b> = retour au normal — même chose avec <b>« Minuscule » / « Tout en minuscules » / « Fin minuscules »</b> (singulier ou pluriel acceptés)<br>"
                "• <b>« Virgule », « Point », « Arobase », « Astérisque »…</b> : insèrent le symbole (ex. adresse e-mail : « Mot camille point arobase mot gmail »)<br>"
                "• <b>« Espace »</b> : insérer un espace<br>"
                "• <b>« Fin épellation »</b> ou <b>« Passer en mode dictée »</b> : fermer la fenêtre et revenir à la dictée normale<br>"
                "• <b>« Valider la correction »</b> : appliquer le texte de la fenêtre (si ouverte depuis la correction)<br>"
                "• <b>« Phénix écoute »</b>, <b>« Phénix repos »</b>, <b>« Couper Phénix »</b>, <b>« Que puis-je dire ? »</b> restent actifs<br>"
                + common
            )
        else:
            state = "<b>État : ÉCOUTE ACTIVE (dictée libre)</b>"
            cmds = (
                "• <b>Dictée libre</b> : parlez normalement, le texte s'écrit dans la fenêtre active<br>"
                "• <b>Aucune ponctuation automatique</b> : le texte s'écrit nu ; dictez <b>« point »</b>, <b>« virgule »</b>, <b>« point d'interrogation »</b> etc. quand vous le souhaitez<br>"
                "• La casse suit la phrase : majuscule seulement au début du texte et après une phrase terminée, minuscule sinon (plus de majuscule forcée à chaque souffle)<br>"
                + spelling_note
                + "• <b>« Phénix repos »</b> : mettre en veille vocale (sans conflit avec Dragon)<br>"
                "• <b>« Couper Phénix »</b> / <b>« Éteindre Phénix »</b> : couper totalement le micro<br>"
                "• <b>« Corriger ça »</b> : ouvrir la fenêtre de correction (jusqu'à 9 alternatives + édition manuelle) du dernier souffle<br>"
                "• <b>« Ouvrir le studio »</b> ou bouton <b>[🎙️ Studio]</b> : ouvrir le Studio d'étalonnage (corpus, mots OTAN, ré-enregistrement) — la dictée se met en veille pendant l'étalonnage et reprend à la fermeture<br>"
                "• <b>« C'était une commande »</b> : si une commande a été écrite à tort comme du texte (ex. « Phénix repos »), efface le segment et ouvre la correction<br>"
                "• <b>« Effacer ça »</b> : supprimer le dernier souffle<br>"
                "• <b>« Annuler sans apprendre »</b> : effacer le dernier souffle SANS apprendre (bafouillage / fausse manip)<br>"
                "• <b>« Presser Entrée »</b> : appuyer sur Entrée<br>"
                "• <b>« Point à la ligne »</b>, <b>« Nouveau paragraphe »</b>, <b>« Virgule »</b>, <b>« Point d'interrogation »</b> etc. "
                "(dans un chat, le saut de ligne utilise <b>Maj+Entrée</b> pour ne pas envoyer le message)<br>"
                "• <b>« Astérisque », « Arobase », « Esperluette », « Dièse »…</b> : insèrent le symbole correspondant<br>"
                "• Formes ambiguës <b>« Euro », « Dollar », « Paragraphe », « Pourcentage »…</b> : le symbole s'écrit d'office ; <b>« Choisir un »</b> (symbole) / <b>« Choisir deux »</b> (le mot) propose le choix dans le champ, à valider<br>"
                + common
            )
        return f"{state}<br><br>{cmds}"

    def _stt_worker_loop(self) -> None:
        """Boucle principale du thread STT : charge Whisper DirectML, consomme les souffles et route les intentions."""
        try:
            # Raccourcis F8/F9 actifs DÈS le démarrage (le chargement du moteur
            # prend plusieurs secondes — pendant ce délai, les touches doivent
            # déjà être écoutées ; toggle_mute/toggle_sleep ignorent proprement
            # tant que le moteur n'est pas prêt).
            self.input_monitor.start()
            self.engine = WhisperDirectMLEngine(repo_id=self.model_repo)
            self.injection_logger.log_action("engine_ready", model_repo=self.model_repo)
            self.capture.start()
            self.injection_logger.log_action("audio_pipeline_started")

            if self.is_muted:
                self.capture.set_paused(True)
                self.hud.set_state(MicState.MUTED)
                self.hud.set_transcript(
                    "Micro coupé — Appuyez sur F8 ou dites « Que puis-je dire ? » (après réactivation) pour l'aide",
                    0.0,
                )
                self.injection_logger.log_action(
                    "initial_state", muted=True, sleeping=False, spelling_mode=self._spelling_mode
                )
            elif self.is_sleeping:
                self.hud.set_state(MicState.SLEEPING)
                self.injection_logger.log_action(
                    "initial_state", muted=False, sleeping=True, spelling_mode=self._spelling_mode
                )
            else:
                self.hud.set_state(MicState.LISTENING)
                self.hud.set_transcript(
                    "Prêt — Dites « Que puis-je dire ? » pour l'aide, « Mode épellation » pour épeler, ou « Couper Phénix »",
                    0.0,
                )
                self.injection_logger.log_action(
                    "initial_state", muted=False, sleeping=False, spelling_mode=self._spelling_mode
                )
        except Exception as e:
            self.injection_logger.log_action(
                "exception",
                where="stt_worker_init",
                error=repr(e),
                traceback=traceback.format_exc(),
            )
            return

        while self._running:
            try:
                segment = self._segment_queue.get()
                if segment is None or not self._running:
                    break
                if self.is_muted:
                    continue

                if not self.is_sleeping:
                    self.hud.set_state(MicState.TRANSCRIBING)
                    self._transcribing_since = time.monotonic()
                self._stage("segment_start")

                fp_match = acoustic_match_for_mode(self.protector, segment, self._spelling_mode)
                # Issue #25 : le texte du document cible (lu via UIA, sans OCR)
                # est ajouté AVANT la transcription — comme Dragon, on profite
                # du mot précédent pour écrire le suivant directement juste.
                # 06/12 : aucun appel UIA profond ni ControlFromHandle ici —
                # le chemin chaud ne touche que le contrôle focalisé (repli
                # historique). La cible n'est liée qu'à l'ouverture de la
                # correction, hors du thread de transcription.
                target = self.target_reader.read()
                self._last_target_text = target.text if target else ""
                if target is None and not self._target_miss_logged:
                    self._target_miss_logged = True
                    self.injection_logger.log_action(
                        "target_read_miss",
                        diagnostic=str(getattr(self.target_reader, "last_diagnostic", "?")),
                        hwnd=int(getattr(self.target_reader, "target_hwnd", 0) or 0),
                    )
                self._stage("target_read")
                prompt_ctx = self.shadow_buffer.recent_context()
                # Mémoire de contexte : texte réellement lu si UIA a répondu,
                # sinon texte déjà dicté. Aucun appel système ici.
                self.context_memory.observe(target.text if target else prompt_ctx)
                retrying = bool(self._correction_open)
                result = self.engine.transcribe(
                    segment,
                    initial_prompt=build_contextual_prompt(
                        self.initial_prompt,
                        prompt_ctx,
                        target_text=target.text if target else None,
                        hint=self.context_memory.prompt_hint(),
                    ),
                    # Redire pendant une correction doit proposer de NOUVELLES
                    # hypothèses : on force le beam (2 hypothèses complètes).
                    beam_alternatives=retrying,
                )
                self._stage("transcribed")
                if retrying:
                    self.injection_logger.log_action(
                        "correction_retry", alternatives=len(result.alternatives)
                    )

                recent_ctx = (
                    self.shadow_buffer.last_segment.injected_text
                    if self.shadow_buffer.last_segment
                    else ""
                )
                arbitrated = self.arbitrator.arbitrate(
                    raw_text=result.text,
                    alternatives=result.alternatives,
                    acoustic_confidence=result.confidence,
                    audio_duration_s=result.audio_duration_s,
                    recent_context_text=prompt_ctx or recent_ctx,
                    acoustic_fp_match=fp_match,
                )
                self._stage("arbitrated")

                # Garde-fou 06/12 : un texte STT démesuré (hallucination qui se
                # répète) faisait bloquer l'analyse. On borne AVANT tout travail.
                self._stage("hallucination_raw")
                if len(arbitrated.best_text) > 2000:
                    self.injection_logger.log_action(
                        "stt_text_capped", length=len(arbitrated.best_text)
                    )
                    arbitrated = replace(arbitrated, best_text=arbitrated.best_text[:2000])

                # Hallucination Whisper connue (14/11, 05/12) : sur du bruit, le
                # décodeur écrit « Sous-titrage … Radio-Canada ». On rejette le
                # souffle AVANT insertion et avant commande, sans toucher à l'audio.
                self._stage("hallucination_arb")
                if is_hallucination(result.text) or is_hallucination(arbitrated.best_text):
                    self.injection_logger.log_action(
                        "hallucination_discarded",
                        raw_stt=result.text,
                        arbitrated=arbitrated.best_text,
                    )
                    arbitrated = replace(arbitrated, best_text="", ranked_alternatives=[])
                self._stage("hallucination_checked")

                # Chantier cœur : utiliser le score de plausibilité aussi en dictée
                # directe, sauf quand le filet acoustique a déjà tranché une
                # commande vitale. On ne remplace que sur marge nette.
                personal = load_personal_vocabulary()
                frequencies = load_choice_frequencies()
                context_text = " ".join(
                    part for part in (prompt_ctx, target.text if target else "") if part
                )
                self._stage("scoring_loaded")
                if fp_match is None and arbitrated.ranked_alternatives:
                    chosen, changed = choose_best_text(
                        arbitrated.best_text,
                        arbitrated.ranked_alternatives,
                        arbitrated.best_text,
                        context_text,
                        personal,
                        self.grammar_checker.is_valid,
                        frequencies,
                        self.language_model,
                    )
                    if changed:
                        self.injection_logger.log_action(
                            "direct_rerank",
                            before=arbitrated.best_text,
                            after=chosen,
                        )
                        arbitrated = replace(arbitrated, best_text=chosen)
                self._stage("reranked")

                # Prototype #39 (opt-in) : quand l'audio ne distingue plus deux
                # formes, le prior de fréquence du français peut trancher. Les
                # candidats phonétiques alimentent AUSSI la fenêtre « Corriger ça »
                # pour que l'utilisateur garde toujours la main.
                if os.environ.get("PHENIX_PHONETIC_RESCORE", "0") == "1" and fp_match is None:
                    extra = phonetic_candidates(arbitrated.best_text)
                    if extra:
                        merged = list(arbitrated.ranked_alternatives)
                        for candidate in extra:
                            if candidate not in merged:
                                merged.append(candidate)
                        arbitrated = replace(arbitrated, ranked_alternatives=merged[:9])
                    rescored, changed, reason = rescore_phonetic(arbitrated.best_text, context_text)
                    if changed:
                        self.injection_logger.log_action(
                            "phonetic_rescore",
                            before=arbitrated.best_text,
                            after=rescored,
                            reason=reason,
                        )
                        arbitrated = replace(arbitrated, best_text=rescored)
                self._stage("phonetic_candidates")

                # Mode strict : on tente d'abord un rabattement GENERAL sur une
                # forme connue proche (vergule -> virgule). Aucun cas écrit à la
                # main : la règle pondère distance, sonorité et origine du mot.
                strict = bool(getattr(self.arbitrator, "enable_strict_dictionary", False))
                if strict:
                    repaired, repairs = repair_text(arbitrated.best_text)
                    if repairs:
                        self.injection_logger.log_action("lexicon_repaired", count=len(repairs))
                        arbitrated = replace(arbitrated, best_text=repaired)

                if not arbitrated.best_text:
                    if not self.is_sleeping and not self.is_muted:
                        self.hud.set_state(MicState.LISTENING)
                    continue

                processed = self.processor.process(
                    arbitrated.best_text,
                    is_sleeping=self.is_sleeping,
                    # Contexte du texte déjà injecté : cohérence casse/espaces
                    # entre souffles (pas de majuscule automatique en tête de souffle).
                    previous_text=recent_ctx,
                )
                self._stage("processed")

                # Mode strict opt-in (`--strict-dict`) : aucun mot inconnu n'est
                # écrit. Les commandes restent traitées (elles ont leur propre
                # vocabulaire) ; seule la dictée est filtrée.
                if strict and processed.intent == VoiceIntentType.DICTATION:
                    rejected = missing_words(arbitrated.best_text)
                    if rejected:
                        self.injection_logger.log_action("lexicon_rejected", count=len(rejected))
                        self.hud.set_transcript(
                            "",
                            0.0,
                            "[Mot inconnu — rien écrit. Dites « Mode épellation » pour l'ajouter]",
                        )
                        self.injection_logger.clear_segment_context()
                        continue

                # Alternatives de correction nettoyées avec les MÊMES règles que le
                # texte dicté (ponctuation dictée, symboles, casse/espaces), choix
                # retenu exclu et dédoublonnage : la fenêtre « Corriger ça » propose
                # ainsi des choix directement comparables à ce qui a été écrit.
                if arbitrated.ranked_alternatives:
                    cleaned_alts = self.processor.format_alternatives(
                        arbitrated.ranked_alternatives,
                        previous_text=recent_ctx,
                        chosen_text=(processed.text_to_inject or arbitrated.best_text),
                    )
                    base_text = processed.text_to_inject or arbitrated.best_text
                    # Retour terrain 05/12 : ni hallucination de sous-titrage, ni
                    # « correction » rigoureusement identique au texte dicté.
                    cleaned_alts = filter_hallucinations(cleaned_alts)
                    if strict:
                        cleaned_alts = [alt for alt in cleaned_alts if not missing_words(alt)]
                    cleaned_alts = [
                        alt
                        for alt in cleaned_alts
                        if alt.strip().casefold() != base_text.strip().casefold()
                    ]
                    # Issue #26 : on écarte les hypothèses contenant des mots
                    # inconnus du dictionnaire, sauf s'ils appartiennent au
                    # vocabulaire personnel. Le texte principal n'est pas touché.
                    # `personal` et `frequencies` ont déjà été chargés pour le
                    # rerank de dictée directe (une seule lecture par souffle).
                    cleaned_alts = filter_alternatives(
                        cleaned_alts,
                        self.grammar_checker.is_valid,
                        personal,
                    )
                    # Issue #23-b : les combinaisons de deux substitutions (bruit
                    # probable) passent APRÈS les hypothèses à une position.
                    cleaned_alts = sort_by_origin(base_text, cleaned_alts)
                    # Chantier cœur : score de pertinence utilisant le texte
                    # réel du document cible, le lexique personnel et les
                    # corrections que l'utilisateur a validées.
                    context_text = " ".join(
                        part for part in (prompt_ctx, target.text if target else "") if part
                    )
                    cleaned_alts = rank_alternatives(
                        cleaned_alts,
                        base_text,
                        context_text,
                        personal,
                        self.grammar_checker.is_valid,
                        frequencies,
                        classify_alternatives(base_text, cleaned_alts),
                        self.language_model,
                        self.context_memory.features(),
                    )
                    if retrying:
                        cleaned_alts = exclude_seen(cleaned_alts, self._seen_alternatives)
                    self._seen_alternatives.update(cleaned_alts)
                    arbitrated = replace(arbitrated, ranked_alternatives=cleaned_alts)
                self._stage("alternatives")

                self._stage("alternatives_ready")

                # Issue #10 : une seule source de vérité, `logs/session_trace.jsonl`
                # (écrit par `trace_logger`, avec latence et alternatives).

                # Trace de session avec audio (rotation bornée) pour savoir ce qui a été réellement dit
                seg_ts = self.trace_logger.log(
                    audio_pcm=segment,
                    raw_stt=result.text,
                    arbitrated=arbitrated.best_text,
                    intent=processed.intent.value,
                    injected=processed.text_to_inject,
                    alternatives=arbitrated.ranked_alternatives,
                    extra={
                        "dur_s": round(result.audio_duration_s, 2),
                        "ms": round(result.total_ms, 0),
                        "plaus": round(arbitrated.plausibility_score, 2),
                        "conf": round(result.confidence, 2),
                        "session_id": self._session_id,
                    },
                )
                seg_audio = f"user_data/session_audio/seg_{seg_ts}.wav" if seg_ts else None
                self.injection_logger.set_segment_context(
                    segment_ts=seg_ts,
                    audio=seg_audio,
                    intent=processed.intent.value,
                    raw_stt=result.text,
                    arbitrated=arbitrated.best_text,
                )
                # Journal de session : trace des commandes reconnues (et intentions) pour diagnostic
                if processed.intent != VoiceIntentType.DICTATION:
                    self.injection_logger.log_action(
                        "command_recognized",
                        intent=processed.intent.value,
                        raw_stt=result.text,
                        arbitrated=arbitrated.best_text,
                        text_to_inject=processed.text_to_inject,
                        target_arg=processed.target_arg,
                        choice_index=processed.choice_index,
                    )

                # Routage des intentions (table intent -> handler, issue #18)
                self._stage("dispatch")
                dispatch_intent(self, processed, result, segment, arbitrated)
                continue
            except Exception as e:
                self.injection_logger.log_action(
                    "exception",
                    where="stt_worker_loop",
                    error=repr(e),
                    traceback=traceback.format_exc(),
                )
                try:
                    self.injection_logger.clear_segment_context()
                except (OSError, RuntimeError, AttributeError) as exc:
                    self.injection_logger.log_action(
                        "cleanup_failed", where="clear_segment_context", error=repr(exc)
                    )
                try:
                    if not self.is_sleeping and not self.is_muted:
                        self.hud.set_state(MicState.LISTENING)
                except (OSError, RuntimeError, AttributeError) as exc:
                    self.injection_logger.log_action(
                        "cleanup_failed", where="reset_hud_state", error=repr(exc)
                    )
            finally:
                # Souffle terminé (ou abandonné) : le watchdog ne doit plus
                # considérer la transcription comme en cours.
                self._transcribing_since = 0.0

    def _stage(self, stage: str) -> None:
        """Journalise l'étape atteinte par un souffle (diagnostic des blocages)."""
        self._last_stage = stage
        if os.environ.get("PHENIX_TRACE_STAGES", "1") == "0":
            return
        now = getattr(self.injection_logger, "log_action_now", None)
        if now is not None:
            now("stt_stage", stage=stage)
        else:
            self.injection_logger.log_action("stt_stage", stage=stage)

    def _check_transcription_watchdog(self) -> None:
        """Débloque l'indicateur si un souffle reste en transcription trop longtemps."""
        # Ce timer vit dans le thread GUI : c'est ici (et seulement ici) que l'on
        # interroge Qt/Win32 pour alimenter le cache utilisé par le thread STT.
        refresh = getattr(self, "_refresh_window_cache", None)
        if refresh is not None:
            refresh()
        since = getattr(self, "_transcribing_since", 0.0)
        if not since or not getattr(self, "_running", False):
            return
        elapsed = time.monotonic() - since
        if elapsed < _STT_STALL_S:
            return
        self._transcribing_since = 0.0
        self.injection_logger.log_action(
            "transcription_stalled",
            seconds=round(elapsed, 1),
            stage=getattr(self, "_last_stage", ""),
        )
        if not self.is_muted and not self.is_sleeping:
            self.hud.set_state(MicState.LISTENING)
        self.hud.set_transcript(
            "", 0.0, "[Transcription interrompue — redictez ou ouvrez la correction]"
        )

    def shutdown(self) -> None:
        """Arrête proprement les moniteurs, la capture audio, le thread STT et ferme l'application Qt."""
        if not self._running:
            return
        self.injection_logger.log_action(
            "session_end",
            reason="shutdown",
            muted=self.is_muted,
            sleeping=self.is_sleeping,
            spelling_mode=self._spelling_mode,
        )
        self._running = False
        self._watchdog.stop()
        try:
            self._segment_queue.put_nowait(None)
        except queue.Full:
            pass
        self.input_monitor.stop()
        self.capture.stop()
        # Vide les writers asynchrones avant de quitter (issues #11/#12).
        self.trace_logger.close()
        self.injection_logger.close()
        self.profile_executor.shutdown(wait=True)
        self.hud.close()
        app = QApplication.instance()
        if app is not None:
            app.quit()


# Au-delà de ce délai sans nouvelle étape, le souffle est considéré bloqué.
# Valeur volontairement large : une transcription GPU légitime prend ~350 ms.
_STT_STALL_S = 20.0


# --- Table de routage des intentions (issue #18) ------------------------------
def dispatch_intent(ctrl: Any, processed: Any, result: Any, segment: Any, arbitrated: Any) -> bool:
    """Filtre le mode épellation puis route `processed` vers le handler enregistré.

    Retourne False si la commande a été ignorée (filtrage épellation), True sinon.
    """
    # Mode épellation : la fenêtre n'écoute QUE lettres / chiffres /
    # symboles / espace (+ sécurité micro/veille/aide). Toute autre
    # commande est ignorée et journalisée (droit de changer d'avis,
    # pas d'effet de bord caché).
    if ctrl._spelling_mode and (
        processed.intent not in SPELLING_ALLOWED_INTENTS
        or (processed.intent == VoiceIntentType.APPLY_CORRECTION and not ctrl._correction_open)
    ):
        ctrl.injection_logger.log_action(
            "spelling_command_ignored",
            intent=processed.intent.value,
            raw_stt=result.text,
        )
        ctrl.injection_logger.clear_segment_context()
        return False

    handler = _INTENT_HANDLERS.get(processed.intent)
    if handler is None:
        return True
    handler(ctrl, processed, result, segment, arbitrated)
    return True


def _handle_mute_mic(ctrl: Any, processed: Any, result: Any, segment: Any, arbitrated: Any) -> None:
    """Handler de l'intention MUTE_MIC (extrait de _stt_worker_loop, comportement identique)."""
    ctrl.mute_mic_completely()
    ctrl.injection_logger.log_action(
        "command_executed", intent=processed.intent.value, result="muted"
    )
    ctrl.injection_logger.clear_segment_context()


def _handle_show_help(
    ctrl: Any, processed: Any, result: Any, segment: Any, arbitrated: Any
) -> None:
    """Handler de l'intention SHOW_HELP (extrait de _stt_worker_loop, comportement identique)."""
    ctrl.toggle_help()
    if ctrl.is_muted:
        ctrl.hud.set_state(MicState.MUTED)
    elif ctrl.is_sleeping:
        ctrl.hud.set_state(MicState.SLEEPING)
    else:
        ctrl.hud.set_state(MicState.LISTENING)
    ctrl.injection_logger.log_action(
        "command_executed", intent=processed.intent.value, help_visible=ctrl._help_visible
    )
    ctrl.injection_logger.clear_segment_context()


def _handle_enter_spelling(
    ctrl: Any, processed: Any, result: Any, segment: Any, arbitrated: Any
) -> None:
    """Handler de l'intention ENTER_SPELLING (extrait de _stt_worker_loop, comportement identique)."""
    ctrl.enter_spelling_mode()
    ctrl.hud.set_transcript(
        "Mode épellation activé — dites Alpha, Bravo, Charlie… "
        "« chiffre 5 », « espace » (« Fin épellation » / "
        "« Passer en mode dictée » pour quitter)",
        result.total_ms,
    )
    ctrl.hud.set_state(MicState.LISTENING)
    ctrl.injection_logger.log_action(
        "command_executed", intent=processed.intent.value, spelling_mode=True
    )
    ctrl.injection_logger.clear_segment_context()


def _handle_exit_spelling(
    ctrl: Any, processed: Any, result: Any, segment: Any, arbitrated: Any
) -> None:
    """Handler de l'intention EXIT_SPELLING (extrait de _stt_worker_loop, comportement identique)."""
    ctrl._exit_spelling_mode()
    ctrl.hud.set_transcript(
        "Mode épellation désactivé — retour à la dictée normale",
        result.total_ms,
    )
    ctrl.hud.set_state(MicState.LISTENING)
    ctrl.injection_logger.log_action(
        "command_executed", intent=processed.intent.value, spelling_mode=False
    )
    ctrl.injection_logger.clear_segment_context()


def _handle_sleep(ctrl: Any, processed: Any, result: Any, segment: Any, arbitrated: Any) -> None:
    """Handler de l'intention SLEEP (transition centralisée dans `set_sleep_state`)."""
    ctrl.set_sleep_state(True, "voice")
    ctrl.injection_logger.log_action(
        "command_executed", intent=processed.intent.value, sleeping=True
    )
    ctrl.injection_logger.clear_segment_context()


def _handle_wake(ctrl: Any, processed: Any, result: Any, segment: Any, arbitrated: Any) -> None:
    """Handler de l'intention WAKE (transition centralisée dans `set_sleep_state`)."""
    ctrl.set_sleep_state(False, "voice")
    ctrl.hud.set_transcript("Écoute reprise — Parlez librement", result.total_ms)
    ctrl.injection_logger.log_action(
        "command_executed", intent=processed.intent.value, sleeping=False
    )
    ctrl.injection_logger.clear_segment_context()


def _handle_press_enter(
    ctrl: Any, processed: Any, result: Any, segment: Any, arbitrated: Any
) -> None:
    """Handler de l'intention PRESS_ENTER (extrait de _stt_worker_loop, comportement identique)."""
    ctrl._close_correction_bar()
    ctrl.shadow_buffer.press_enter_key()
    ctrl.hud.set_transcript("[Touche Entrée ↵]", result.total_ms)
    ctrl.hud.set_state(MicState.LISTENING)
    ctrl.injection_logger.log_action("command_executed", intent=processed.intent.value)
    ctrl.injection_logger.clear_segment_context()


def _handle_oups_no_learn(
    ctrl: Any, processed: Any, result: Any, segment: Any, arbitrated: Any
) -> None:
    """Handler de l'intention OUPS_NO_LEARN (extrait de _stt_worker_loop, comportement identique)."""
    if ctrl._correction_open:
        # Si le volet de correction est ouvert, « Annuler sans apprendre » le passe en mode SANS apprendre
        ctrl._learn_on_correction = False
        last = ctrl.shadow_buffer.last_segment
        if last:
            ctrl.hud.show_correction_panel(
                last.injected_text,
                last.alternatives[:9],
                learn_enabled=False,
            )
        ctrl.injection_logger.log_action(
            "command_executed", intent=processed.intent.value, mode="disable_learn_in_correction"
        )
    else:
        ctrl.oups_scratch_without_learning()
        ctrl.injection_logger.log_action(
            "command_executed", intent=processed.intent.value, mode="scratch_no_learn"
        )
    ctrl.hud.set_state(MicState.LISTENING)
    ctrl.injection_logger.clear_segment_context()


def _handle_scratch_last(
    ctrl: Any, processed: Any, result: Any, segment: Any, arbitrated: Any
) -> None:
    """Handler de l'intention SCRATCH_LAST (extrait de _stt_worker_loop, comportement identique)."""
    ctrl._close_correction_bar()
    ctrl.shadow_buffer.scratch_last(discard_audio=False)
    ctrl.hud.set_transcript("[Dernier souffle effacé]", result.total_ms)
    ctrl.hud.set_state(MicState.LISTENING)
    ctrl.injection_logger.log_action("command_executed", intent=processed.intent.value)
    ctrl.injection_logger.clear_segment_context()


def _handle_revise_command(
    ctrl: Any, processed: Any, result: Any, segment: Any, arbitrated: Any
) -> None:
    """Handler de l'intention REVISE_COMMAND (extrait de _stt_worker_loop, comportement identique)."""
    # « C'était une commande » : efface le texte dicté à tort et ouvre la correction sur le segment concerné
    ctrl._close_correction_bar()
    erased = ctrl.shadow_buffer.scratch_last(discard_audio=False)
    ctrl.hud.set_transcript(
        "[Commande reconnue à posteriori — segment effacé, corrigez ou validez la commande]",
        result.total_ms,
    )
    if erased is not None:
        ctrl.hud.show_correction_panel(
            erased.raw_text,
            [],
            learn_enabled=ctrl._learn_on_correction,
        )
    ctrl.injection_logger.log_action(
        "command_executed",
        intent=processed.intent.value,
        erased_text=(erased.injected_text if erased else None),
        erased_raw=(erased.raw_text if erased else None),
        result=("opened_correction" if erased else "no_segment"),
    )
    ctrl.hud.set_state(MicState.LISTENING)
    ctrl.injection_logger.clear_segment_context()


def _handle_open_correction(
    ctrl: Any, processed: Any, result: Any, segment: Any, arbitrated: Any
) -> None:
    """Handler de l'intention OPEN_CORRECTION (extrait de _stt_worker_loop, comportement identique)."""
    if processed.target_arg:
        # « Corriger X » : X est cherché dans le DOCUMENT via UIA (issue #25),
        # pas seulement dans les souffles mémorisés.
        ctrl.correct_target(processed.target_arg, getattr(processed, "occurrence", 0))
    else:
        ctrl.open_correction_for_last()
    ctrl.hud.set_state(MicState.LISTENING)
    ctrl.injection_logger.log_action(
        "command_executed", intent=processed.intent.value, target_arg=processed.target_arg
    )
    ctrl.injection_logger.clear_segment_context()


def _handle_open_studio(
    ctrl: Any, processed: Any, result: Any, segment: Any, arbitrated: Any
) -> None:
    """Handler de l'intention OPEN_STUDIO (extrait de _stt_worker_loop, comportement identique)."""
    # Signal → thread GUI (ouvrir une fenêtre depuis le thread STT
    # n'est pas sûr) ; la dictée se met en veille tout seul.
    ctrl.hud.signals.studio_requested.emit()
    ctrl.hud.set_transcript(
        "[Studio d'étalonnage ouvert — la dictée est en veille pendant l'étalonnage]",
        result.total_ms,
    )
    ctrl.injection_logger.log_action("command_executed", intent=processed.intent.value)
    ctrl.injection_logger.clear_segment_context()


def _handle_choose_alt(
    ctrl: Any, processed: Any, result: Any, segment: Any, arbitrated: Any
) -> None:
    """Handler de l'intention CHOOSE_ALT (extrait de _stt_worker_loop, comportement identique)."""
    ctrl.apply_correction_choice(processed.choice_index)
    ctrl.hud.set_state(MicState.LISTENING)
    ctrl.injection_logger.log_action(
        "command_executed", intent=processed.intent.value, choice_index=processed.choice_index
    )
    ctrl.injection_logger.clear_segment_context()


def _handle_apply_correction(
    ctrl: Any, processed: Any, result: Any, segment: Any, arbitrated: Any
) -> None:
    """Handler de l'intention APPLY_CORRECTION (extrait de _stt_worker_loop, comportement identique)."""
    if ctrl._correction_open:
        ctrl.apply_pending_correction()
    elif processed.text_to_inject:
        ctrl.shadow_buffer.inject_and_record(
            text_to_inject=processed.text_to_inject,
            raw_text=result.text,
            alternatives=arbitrated.ranked_alternatives[:9],
            audio_pcm=segment,
        )
    ctrl.hud.set_state(MicState.LISTENING)
    ctrl.injection_logger.log_action(
        "command_executed", intent=processed.intent.value, correction_open=ctrl._correction_open
    )
    ctrl.injection_logger.clear_segment_context()


def _handle_select_target(
    ctrl: Any, processed: Any, result: Any, segment: Any, arbitrated: Any
) -> None:
    """Handler de l'intention SELECT_TARGET (extrait de _stt_worker_loop, comportement identique)."""
    ok = ctrl.shadow_buffer.select_word_in_last_segments(processed.target_arg)
    msg = (
        f"[Sélectionné : « {processed.target_arg} »]"
        if ok
        else f"[Mot introuvable : « {processed.target_arg} »]"
    )
    ctrl.hud.set_transcript(msg, result.total_ms)
    ctrl.hud.set_state(MicState.LISTENING)
    ctrl.injection_logger.log_action(
        "command_executed", intent=processed.intent.value, target_arg=processed.target_arg, found=ok
    )
    ctrl.injection_logger.clear_segment_context()


# Dictée de texte : si le volet « Corriger ça » est ouvert, la nouvelle dictée est
# proposée dans le champ de correction SANS application automatique (anti-bafouillage / anti-coupure).
# L'utilisateur doit valider explicitement (bouton, « Valider la correction », ou choix 1…9).


def _handle_dictation(
    ctrl: Any, processed: Any, result: Any, segment: Any, arbitrated: Any
) -> None:
    """Handler de l'intention DICTATION (extrait de _stt_worker_loop, comportement identique)."""
    inject_text = processed.text_to_inject
    # Mode épellation (alphabet radio) : convertir les mots NATO en
    # lettres, sans ponctuation auto. Filtrage sur l'utile : si le
    # STT n'a rien d'utile, on cherche dans ses alternatives (« M. »
    # parmi les hypothèses de « Make. ») puis on REJETTE explicitement
    # — plus jamais de silence en mode épellation.
    spelling_rejected: str | None = None
    if ctrl._spelling_mode:
        # Commandes de casse dites à l'orthographe naturelle
        # (« Majuscule », « Tout en majuscules », « Fin majuscules »
        # + minuscules ; singulier/pluriel acceptés — « s » muet).
        # Elles ne produisent aucun texte : juste un changement d'état.
        casing_cmd = spelling_casing_command(result.text, result.alternatives)
        if casing_cmd is not None:
            ctrl._spelling_casing.apply_command(casing_cmd)
            ctrl.hud.set_transcript(
                _SPELLING_CASING_LABELS[casing_cmd],
                result.total_ms,
                "[Mode épellation — lettres OTAN, « espace », « Fin épellation »]",
            )
            ctrl.injection_logger.log_action(
                "spelling_casing_command",
                command=casing_cmd,
                raw_stt=result.text,
            )
            if not ctrl.is_sleeping and not ctrl.is_muted:
                ctrl.hud.set_state(MicState.LISTENING)
            ctrl.injection_logger.clear_segment_context()
            return
        inject_text, spelling_rejected, nato_hit = spelling_with_acoustic_net(
            ctrl.protector, segment, result.text, result.alternatives
        )
        if nato_hit is not None:
            ctrl.injection_logger.log_action(
                "spelling_acoustic_match",
                nato_word=nato_hit[0],
                distance=round(nato_hit[1], 4),
                letter=inject_text,
                raw_stt=result.text,
            )
        if inject_text:
            # Casse active : « Majuscule » consommée par la 1re lettre,
            # « Tout en majuscules » persiste jusqu'à « Fin majuscules ».
            inject_text = ctrl._spelling_casing.apply_to_text(inject_text)
    # Forme orale ambiguë (« euro », « paragraphe »…) : le symbole est inséré
    # par défaut et une popup propose aussi le mot dicté (voix « choix un /
    # deux » ou clic), façon Dragon. Alternative complète = [symbole, mot].
    show_symbol_popup = (
        not ctrl._spelling_mode and not ctrl._correction_open and bool(processed.symbol_choices)
    )
    if inject_text:
        if ctrl._correction_open:
            if ctrl._spelling_mode:
                # Épellation depuis la correction : chaque chunk
                # s'INSÈRE à la position du curseur du champ actif
                # (épellation si ouverte, sinon correction) — le
                # curseur cliqué n'est plus ignoré. Rien n'est
                # inséré dans l'éditeur avant validation explicite.
                proposed, new_cursor = insert_chunk_at_cursor(
                    ctrl._pending_correction_text,
                    inject_text,
                    ctrl.hud.active_insert_position(),
                )
            else:
                # Nouvelle dictée : remplace la proposition (pas
                # d'append hors épellation). Seuls les retours à
                # la ligne résiduels sont rognés — les espaces de
                # tête/queue du texte dicté sont conservés.
                proposed = inject_text.strip("\r\n")
                new_cursor = len(proposed)
            ctrl._pending_correction_text = proposed
            # Les DEUX champs sont réécrits avec le curseur
            # RESTAURÉ juste après l'insertion.
            ctrl.hud.set_correction_edit_text(proposed, cursor=new_cursor)
            if ctrl._spelling_mode:
                ctrl.hud.set_spelling_text(proposed, cursor=new_cursor)
            ctrl.injection_logger.log_action(
                "dictation_proposed_to_correction",
                text=proposed,
                spelling_mode=ctrl._spelling_mode,
                raw_stt=result.text,
            )
            mode_tag = " [Épellation]" if ctrl._spelling_mode else ""
            ctrl.hud.set_transcript(
                proposed,
                result.total_ms,
                f"[Proposition de correction{mode_tag} — cliquez « Appliquer » ou dites « Valider la correction »]",
            )
        else:
            # Issue #25 : la typographie tient compte du caractère réellement
            # présent dans le document avant le curseur (texte tapé inclus).
            # Le texte UIA a déjà été lu avant la transcription : on réutilise
            # ce cache au lieu de faire une seconde lecture coûteuse.
            preceding = getattr(ctrl, "_last_target_text", "")
            memory = getattr(ctrl, "context_memory", None)
            if not preceding and memory is not None:
                # UIA muette (Chromium) : la mémoire RAM garde le dernier
                # caractère utile, y compris une parenthèse tapée à la main.
                preceding = memory.preceding_char()
            if preceding:
                inject_text = adapt_typography_to_target(inject_text, preceding[-1])
            seg_alternatives = (
                processed.symbol_choices
                if show_symbol_popup
                else arbitrated.ranked_alternatives[:9]
            )
            if not show_symbol_popup and not ctrl._spelling_mode:
                # Variantes d'accord (Lexique383) du texte dicté : la
                # boîte « Corriger ça » propose TOUTES les formes réelles
                # (même grammaticalement fautives au contexte près) ;
                # le texte écrit par défaut, lui, reste correct.
                seg_alternatives = merge_agreement_alternatives(inject_text, seg_alternatives)
                # Hypothèses d'homophones (retour 05/12) : « a/à », « son/sont »…
                # Le moteur phonémique local ne touche pas au texte écrit.
                seg_alternatives = merge_homophone_alternatives(inject_text, seg_alternatives)
                seg_alternatives = filter_alternatives(
                    seg_alternatives,
                    ctrl.grammar_checker.is_valid,
                    load_personal_vocabulary(),
                )
            if not show_symbol_popup:
                # Une popup de symbole éventuellement ouverte sur un segment précédent est obsolète.
                ctrl.hud.hide_symbol_choice()
            # Issue #23-a : étiquette l'origine de CHAQUE suggestion réellement
            # affichée et journalise la liste finale (les logs précédents
            # n'enregistraient que les alternatives STT, avant fusion des accords).
            suggestion_origins = classify_alternatives(
                inject_text,
                seg_alternatives,
                processed.symbol_choices if show_symbol_popup else [],
            )
            ctrl.injection_logger.log_action(
                "suggestions_shown",
                raw_stt=result.text,
                chosen=inject_text,
                alternatives=seg_alternatives,
                origins=suggestion_origins,
            )
            ctrl.shadow_buffer.inject_and_record(
                text_to_inject=inject_text,
                raw_text=result.text,
                alternatives=seg_alternatives,
                alternative_origins=suggestion_origins,
                audio_pcm=segment,
            )
            if memory is not None:
                memory.observe(inject_text)
            if ctrl._spelling_mode:
                # Miroir dans la fenêtre d'épellation (insertion directe)
                ctrl.hud.append_spelling_text(inject_text)
            alt_preview = (
                f"(Alt: {arbitrated.ranked_alternatives[0]})"
                if arbitrated.ranked_alternatives and not ctrl._spelling_mode
                else ""
            )
            display_text = inject_text
            if ctrl._spelling_mode:
                alt_preview = "[Épellation]"
            elif show_symbol_popup:
                alt_preview = (
                    f"[Symbole « {processed.symbol_char} » — « choix un » = symbole, "
                    "« choix deux » = mot — proposition à valider]"
                )
            ctrl.hud.set_transcript(display_text, result.total_ms, alt_preview)
            if show_symbol_popup:
                ctrl.hud.show_symbol_choice(
                    processed.symbol_form,
                    [
                        f"{processed.symbol_char} (symbole)",
                        f"{processed.symbol_form} (mot)",
                    ],
                )
                ctrl.injection_logger.log_action(
                    "symbol_choice_popup",
                    form=processed.symbol_form,
                    symbol=processed.symbol_char,
                    text=inject_text,
                )
    else:
        if spelling_rejected is not None:
            # Rejet explicite en mode épellation : on montre ce qui
            # n'a pas été reconnu (l'utilisateur sait qu'il faut
            # redire la lettre) — plus jamais de silence.
            ctrl.hud.set_transcript(
                f"❌ Épellation non reconnue : « {spelling_rejected} »",
                result.total_ms,
                "[Mode épellation — dites une lettre (alphabet radio), "
                "« espace », « chiffre X » ou « Fin épellation »]",
            )
            ctrl.injection_logger.log_action(
                "spelling_rejected",
                raw_stt=result.text,
                spelling_mode=True,
            )
        else:
            ctrl.injection_logger.log_action(
                "dictation_empty",
                spelling_mode=ctrl._spelling_mode,
                raw_stt=result.text,
            )

    if not ctrl.is_sleeping and not ctrl.is_muted:
        ctrl.hud.set_state(MicState.LISTENING)
    ctrl.injection_logger.clear_segment_context()


# Commandes paramétrées du registre (issue #27) : un verbe, une cible, un handler.
def _cmd_corriger(ctrl: Any, processed: Any) -> None:
    ctrl.correct_target(processed.target_arg, getattr(processed, "occurrence", 0))


def _cmd_selectionner(ctrl: Any, processed: Any) -> None:
    ctrl.select_target(processed.target_arg, getattr(processed, "occurrence", 0))


def _cmd_copier(ctrl: Any, _processed: Any) -> None:
    ctrl.copy_selection()


def _cmd_restaurer(ctrl: Any, processed: Any) -> None:
    ctrl.restore_profile_snapshot(processed.target_arg)


_COMMAND_HANDLERS = {
    "corriger": _cmd_corriger,
    "sélectionner": _cmd_selectionner,
    "copier": _cmd_copier,
    "restaurer": _cmd_restaurer,
}


def _handle_command(ctrl: Any, processed: Any, result: Any, segment: Any, arbitrated: Any) -> None:
    """Dispatche une commande paramétrée vers son handler (table, pas d'enum)."""
    handler = _COMMAND_HANDLERS.get(processed.command_name)
    if handler is None:
        ctrl.injection_logger.log_action("unknown_command", name=processed.command_name)
        return
    handler(ctrl, processed)


_INTENT_HANDLERS = {
    VoiceIntentType.COMMAND: _handle_command,
    VoiceIntentType.MUTE_MIC: _handle_mute_mic,
    VoiceIntentType.SHOW_HELP: _handle_show_help,
    VoiceIntentType.ENTER_SPELLING: _handle_enter_spelling,
    VoiceIntentType.EXIT_SPELLING: _handle_exit_spelling,
    VoiceIntentType.SLEEP: _handle_sleep,
    VoiceIntentType.WAKE: _handle_wake,
    VoiceIntentType.PRESS_ENTER: _handle_press_enter,
    VoiceIntentType.OUPS_NO_LEARN: _handle_oups_no_learn,
    VoiceIntentType.SCRATCH_LAST: _handle_scratch_last,
    VoiceIntentType.REVISE_COMMAND: _handle_revise_command,
    VoiceIntentType.OPEN_CORRECTION: _handle_open_correction,
    VoiceIntentType.OPEN_STUDIO: _handle_open_studio,
    VoiceIntentType.CHOOSE_ALT: _handle_choose_alt,
    VoiceIntentType.APPLY_CORRECTION: _handle_apply_correction,
    VoiceIntentType.SELECT_TARGET: _handle_select_target,
    VoiceIntentType.DICTATION: _handle_dictation,
}


def main() -> None:
    """Point d'entrée CLI de Phénix Voice : parse les options, lance le contrôleur et la boucle Qt."""
    parser = argparse.ArgumentParser(
        description="Phénix Voice — Dictée universelle adaptative accélérée sur GPU AMD"
    )
    parser.add_argument(
        "--model",
        default="onnx-community/whisper-large-v3-turbo",
        help="Identifiant HuggingFace du modèle ONNX Whisper",
    )
    parser.add_argument(
        "--prompt",
        default=None,
        help="Prompt lexical initial pour orienter le vocabulaire",
    )
    parser.add_argument(
        "--sleep",
        action="store_true",
        help="Démarrer en mode veille vocale (« Phénix repos »)",
    )
    parser.add_argument(
        "--mute",
        action="store_true",
        help="Démarrer avec le micro totalement coupé (OFF — activer par F8 ou clic)",
    )
    parser.add_argument(
        "--strict-dict",
        action="store_true",
        help="Activer le dictionnaire déterministe A->B à 100 %% (désactivé par défaut au profit de l'Arbitre de Plausibilité)",
    )
    args = parser.parse_args()

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    controller = PhenixVoiceController(
        model_repo=args.model,
        initial_prompt=args.prompt,
        start_sleeping=args.sleep,
        start_muted=args.mute,
        strict_dictionary=args.strict_dict,
    )
    controller.start()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
