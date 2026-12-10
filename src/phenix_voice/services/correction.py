"""Service de correction anti-dérive extrait du contrôleur (issue #18).

Mixin de méthodes : Spotlight sur la fenêtre de correction, apprentissage validé,
réécoute du souffle et remplacement des souffles d'une phrase. L'état reste celui
du contrôleur (`self`) : aucun comportement modifié, seul le fichier change.
"""

from __future__ import annotations

import ctypes
import json
import os
import re
import time
import unicodedata
import wave
from pathlib import Path
from typing import Any

import numpy as np
import sounddevice as sd
from PySide6.QtCore import QTimer

from phenix_voice.os_control.win32_api import focus_window, user32
from phenix_voice.postprocess.coherence import is_textual_only_correction
from phenix_voice.postprocess.homophones import are_homophones, similar_sounding
from phenix_voice.postprocess.lexical_filter import load_personal_vocabulary
from phenix_voice.postprocess.strict_lexicon import refresh as refresh_strict_lexicon
from phenix_voice.ui.hud import MicState

# Mots d'une phrase (apostrophes incluses), pour la recherche phonétique de repli.
_WORD_RE = re.compile(r"[A-Za-zÀ-ÿŒœÆæ]+(?:['’][A-Za-zÀ-ÿŒœÆæ]+)*")


def _grammar_key(bad: str, good: str) -> str:
    """Identifiant stable d'une suggestion grammaticale (sans casse ni accents).

    Sert à mémoriser les refus : « Ok » → « OK » et « ok » → « OK » sont le même
    correctif, même si le texte dicté change de casse d'un souffle à l'autre.
    """

    def folded(value: str) -> str:
        decomposed = unicodedata.normalize("NFKD", (value or "").casefold())
        return " ".join(
            "".join(ch for ch in part if not unicodedata.combining(ch))
            for part in decomposed.split()
        )

    return f"{folded(bad)}\t{folded(good)}"


def _segment_spans(segments: list[Any]) -> list[tuple[int, int, str]]:
    """Décalage de chaque souffle dans la phrase reconstruite."""
    spans: list[tuple[int, int, str]] = []
    cursor = 0
    for segment in segments:
        text = segment.injected_text
        spans.append((cursor, cursor + len(text), text))
        cursor += len(text)
    return spans


def _tail_replacement(
    segments: list[Any], start: int, end: int, replacement: str
) -> tuple[int, str, str]:
    """Prépare un remplacement qui ne touche QUE les souffles concernés.

    Retourne `(nombre_de_souffles_à_effacer, préfixe, suffixe)`. Le texte injecté
    sera `préfixe + nouveau + suffixe` : il correspond exactement aux souffles
    que `replace_last_n()` va effacer. Cela élimine la duplication (« Corriger
    X » qui réécrivait la phrase entière en n'effaçant qu'un souffle) et le
    défacement par correction grammaticale (retour 06/12, 17:33).
    """
    spans = _segment_spans(segments)
    index = next((i for i, (s, e, _text) in enumerate(spans) if s < end and e > start), None)
    if index is None:
        return 0, "", ""
    tail = "".join(segment.injected_text for segment in segments[index:])
    offset = max(0, start - spans[index][0])
    length = max(0, end - start)
    return len(segments) - index, tail[:offset], tail[offset + length :]


class CorrectionMixin:
    """Méthodes de correction du contrôleur (mixin sans état propre)."""

    def _bind_reader_target(self) -> None:
        """Transmet le HWND du document au lecteur UIA (sinon il lit le HUD)."""
        reader = getattr(self, "target_reader", None)
        if reader is not None and hasattr(reader, "target_hwnd"):
            reader.target_hwnd = int(getattr(self, "_correction_target_hwnd", 0) or 0)

    def _is_own_window(self, hwnd: int) -> bool:
        """Vrai si `hwnd` est une fenêtre Phénix — comparaison d'entiers purs.

        RACINE du blocage 06/12 : cette méthode appelait `winId()` sur des widgets
        Qt depuis le thread STT. Un appel Qt cross-thread peut attendre le thread
        GUI indéfiniment. Les HWND sont désormais mis en cache par le thread GUI
        (voir `_refresh_window_cache`) ; aucun Qt/Win32 ici.
        """
        return bool(hwnd) and hwnd in getattr(self, "_own_hwnds", frozenset())

    def _refresh_window_cache(self) -> None:
        """Rafraîchit les HWND depuis le **thread GUI** (timer watchdog).

        C'est le seul endroit autorisé à interroger Qt et la fenêtre active.
        Le thread STT ne lit ensuite que des entiers déjà calculés.
        """
        hud = getattr(self, "hud", None)
        own = getattr(hud, "own_hwnds", None)
        if own is not None:
            try:
                self._own_hwnds = frozenset(int(h) for h in own())
            except (OSError, TypeError, RuntimeError, ValueError):
                pass
        try:
            fg = int(user32.GetForegroundWindow() or 0)
        except OSError:
            fg = 0
        if fg and not self._is_own_window(fg):
            self._foreground_hwnd = fg
            buffer = ctypes.create_unicode_buffer(512)
            try:
                user32.GetWindowTextW(fg, buffer, 512)
                self._foreground_title = (buffer.value or "").strip()
            except (OSError, AttributeError):
                self._foreground_title = ""
        setter = getattr(getattr(self, "injection_logger", None), "set_foreground", None)
        if setter is not None:
            setter(fg, getattr(self, "_foreground_title", ""))

    def _remember_correction_target(self) -> None:
        """Mémorise la cible depuis le cache GUI — aucun appel Win32/Qt ici."""
        fg = int(getattr(self, "_foreground_hwnd", 0) or 0)
        if fg and not self._is_own_window(fg):
            self._correction_target_hwnd = fg

    def _update_reader_target_from_foreground(self) -> None:
        """Transmet au lecteur UIA le HWND cible déjà mis en cache par le GUI."""
        reader = getattr(self, "target_reader", None)
        if reader is None or not hasattr(reader, "target_hwnd"):
            return
        fg = int(getattr(self, "_foreground_hwnd", 0) or 0)
        if fg and not self._is_own_window(fg):
            reader.target_hwnd = fg

    def _grammar_fixes(self) -> list[tuple[str, str, int, str]]:
        """Construit les correctifs grammatices encore acceptés pour la phrase en cours.

        Chaque entrée est `(libellé, texte corrigé, nombre de souffles, clé de refus)`.
        Deux garde-fous issus du terrain 05/12 :
          1. une suggestion identique à l'original (à la casse près) est écartée ;
          2. l'application est limitée au dernier souffle quand l'erreur y est,
             afin de ne pas réécrire toute la phrase avec une majuscule initiale.
        """
        rejected = getattr(self, "_rejected_grammar", set())
        context, segments = self.shadow_buffer.current_sentence()
        issues = self.grammar_checker.check(context)
        fixes: list[tuple[str, str, int, str]] = []
        for issue in issues[:3]:
            if not issue.suggestions:
                continue
            bad = context[issue.start : issue.end]
            good = issue.suggestions[0]
            # Un mot du vocabulaire personnel (ex. « Whisper ») ne doit pas
            # être « corrigé » par Grammalecte : l'utilisateur l'a validé.
            if bad.casefold() in load_personal_vocabulary():
                continue
            key = _grammar_key(bad, good)
            if key in rejected or key.split("\t")[0] == key.split("\t")[1]:
                # Déjà refusé, ou simple variation de casse (« Ok » → « OK ») :
                # l'utilisateur a jugé ces propositions sans intérêt.
                continue
            # On ne réécrit QUE la queue de phrase à partir du souffle qui
            # contient l'erreur. Le texte injecté correspond exactement aux
            # souffles que `replace_last_n` effacera (anti-déplacement 06/12).
            count, prefix, suffix = _tail_replacement(segments, issue.start, issue.end, good)
            if count <= 0:
                continue
            fixes.append((f"🔧 {bad} → {good}", prefix + good + suffix, count, key))
        return fixes

    def reject_grammar_fix(self, key: str) -> None:
        """Refuse une suggestion grammaticale pour cette session, sans rouvrir la fenêtre."""
        rejected = getattr(self, "_rejected_grammar", None)
        if rejected is None:
            rejected = set()
            self._rejected_grammar = rejected
        rejected.add(key)
        self.injection_logger.log_action("grammar_rejected", key=key)
        hide = getattr(self.hud, "reject_grammar", None)
        if hide is not None:
            hide(key)
        self.hud.set_transcript(
            "[Suggestion grammaticale refusée — elle ne sera plus proposée]", 0.0
        )

    def open_correction_for_last(self) -> None:
        """Ouvre le volet de correction sur le dernier segment dicté."""
        last = self.shadow_buffer.last_segment
        if last is None:
            self.hud.set_transcript("[Aucun segment récent à corriger]", 0.0)
            return
        helper = getattr(self, "_restore_listening_state", None)
        if helper is not None:
            helper()
        self._remember_correction_target()
        self._correction_open = True
        # Ne pas réactiver l'apprentissage à chaque ouverture : l'utilisateur
        # doit le choisir explicitement (retour 08/12).
        self._pending_correction_text = last.injected_text.strip()
        self.hud.hide_symbol_choice()
        # Issue #25 : lecture seule du document cible (jamais le contenu dans les logs).
        self._bind_reader_target()
        try:
            target = self.target_reader.read(deep=True)
            if target is not None:
                self.injection_logger.log_action(
                    "target_text_read",
                    window=target.window,
                    length=len(target.text),
                    caret=target.caret,
                )
            else:
                # Repli : les accords continuent avec le texte déjà dicté
                # (ShadowBuffer). On trace le diagnostic UIA sans jamais
                # journaliser le contenu du document.
                self.injection_logger.log_action(
                    "target_text_read_miss",
                    diagnostic=str(
                        getattr(getattr(self, "target_reader", None), "last_diagnostic", "?")
                    ),
                )
        except Exception as e:
            self.injection_logger.log_action("target_text_read_failed", error=repr(e))
        # Issue #23 : le contrôle grammatical ne tourne QU'ICI (jamais sur le
        # chemin chaud de la dictée) et ne propose que des pistes à valider.
        grammar_fixes: list[tuple[str, str, int, str]] = []
        try:
            grammar_fixes = self._grammar_fixes()
            grammar_hint = " · ".join(fix[0] for fix in grammar_fixes)
            self.injection_logger.log_action(
                "grammar_check", issues=len(grammar_fixes), hint=grammar_hint
            )
        except Exception as e:
            grammar_hint = ""
            self.injection_logger.log_action("grammar_check_failed", error=repr(e))
        self.hud.show_correction_panel(
            last.injected_text,
            last.alternatives[:9],
            learn_enabled=self._learn_on_correction,
            origins=last.alternative_origins[:9],
            grammar_hint=grammar_hint,
            grammar_fixes=grammar_fixes,
        )

    def apply_grammar_replacement(self, new_text: str, count: int) -> None:
        """Propose une suggestion grammaticale dans le champ, SANS l'appliquer.

        Retour 06/12 : un clic sur le bouton appliquait directement dans le
        document. On suit maintenant la règle générale : toute correction passe
        par le champ et une validation explicite. `count` est mémorisé avec le
        texte pour que la validation sache combien de souffles remplacer.
        """
        self._remember_correction_target()
        self._correction_open = True
        self._pending_correction_text = new_text
        self._pending_correction_count = max(1, int(count or 1))
        self.hud.set_correction_edit_text(new_text, cursor=len(new_text))
        self.hud.set_grammar_enabled(False)
        self.injection_logger.log_action(
            "grammar_proposed", count=self._pending_correction_count, text=new_text
        )
        self.hud.set_transcript(
            new_text, 0.0, "[Correction grammaticale proposée — validez pour appliquer]"
        )

    def _refresh_correction_after_apply(self) -> None:
        """Ne réouvre la fenêtre que s'il reste un correctif grammatical à proposer."""
        try:
            fixes_helper = getattr(self, "_grammar_fixes", None)
            if fixes_helper is not None:
                if not fixes_helper():
                    # Plus aucun correctif accepté (tout a été appliqué ou refusé).
                    return
            else:
                context, _segments = self.shadow_buffer.current_sentence()
                issues = self.grammar_checker.check(context)
                if not any(issue.suggestions for issue in issues):
                    return
        except Exception:
            # En cas d'erreur, on ne réouvre pas : mieux vaut ne pas importuner.
            return
        try:
            QTimer.singleShot(0, self.open_correction_for_last)
        except Exception:
            self.open_correction_for_last()

    def add_spoken_form_from_correction(
        self, written_text: str, heard_text: str | None = None
    ) -> None:
        """Ajoute une forme orale personnelle depuis le volet de correction :
        « si tu entends [forme orale], écris [texte saisi] » (dictionnaire
        personnel `user_data/spoken_forms.json`, prioritaire sur les règles).

        `heard_text` vient du champ oral libre de la fenêtre de correction
        (issue #44) ; vide, on retombe sur le dernier souffle dicté. Sans
        souffle récent NI forme orale saisie, l'éditeur de vocabulaire s'ouvre
        au lieu de ne rien faire.
        """
        last = self.shadow_buffer.last_segment
        written = (written_text or "").strip()
        heard = (heard_text or "").strip()
        if not heard and last is not None:
            heard = (last.raw_text or "").strip()
        if not written or not heard:
            opener = getattr(self, "open_vocabulary_editor", None)
            if opener is not None:
                opener(written=written, spoken=heard)
            else:
                self.hud.set_transcript("[Aucune forme orale à ajouter]", 0.0)
            return
        ok = self.processor.spoken_forms.add(heard, written)
        # Le fragment réellement enseigné (diff) si dispo, sinon la phrase entière
        recorded = getattr(self.processor.spoken_forms, "last_recorded", None)
        h, w = recorded if (ok and recorded) else (heard, written)
        if ok:
            # Issue #5 : la règle mot-à-mot est désormais apprise dans
            # `learned_rules.json`, pas seulement dans le dictionnaire de formes.
            engine = getattr(self.processor, "rule_engine", None)
            if engine is not None:
                engine.learn_word_mapping(h, w)
                self.arbitrator.reload()
            refresh_strict_lexicon()
            msg = f"[Forme orale ajoutée : « {h} » → « {w} »]"
        else:
            msg = "[Forme orale non ajoutée (texte identique ou trop court)]"
        self.hud.set_transcript(msg, 0.0)
        self.injection_logger.log_action(
            "spoken_form_added",
            heard=heard,
            written=written,
            form_heard=h,
            form_written=w,
            ok=ok,
        )

    def toggle_correction_learn_mode(self) -> None:
        """Bascule entre « Corriger & Apprendre » et « Corriger SANS apprendre (Oups) »."""
        self._learn_on_correction = not self._learn_on_correction
        last = self.shadow_buffer.last_segment
        if last is not None and self._correction_open:
            self.hud.show_correction_panel(
                last.injected_text,
                last.alternatives[:9],
                learn_enabled=self._learn_on_correction,
            )

    def apply_correction_choice(self, choice_1_based: int) -> None:
        """Propose l'alternative choisie (1, 2 ou 3) dans le champ de correction.

        AUCUNE insertion immédiate : la proposition reste dans le champ et
        l'utilisateur valide ensuite explicitement (« Valider la correction »
        ou bouton [Appliquer la correction]). Il a toujours le droit de
        changer d'avis ou de s'être trompé.
        """
        last = self.shadow_buffer.last_segment
        if last is None:
            self.hud.set_transcript("[Aucun segment récent à corriger]", 0.0)
            return
        idx = choice_1_based - 1
        if idx < 0 or idx >= len(last.alternatives):
            self.hud.set_transcript(f"[Alternative {choice_1_based} indisponible]", 0.0)
            return
        replacement = last.alternatives[idx]
        self._remember_correction_target()
        was_open = bool(getattr(self, "_correction_open", False))
        self._correction_open = True
        self._pending_correction_text = replacement
        if not was_open:
            self.hud.show_correction_panel(
                last.injected_text,
                last.alternatives[:9],
                learn_enabled=self._learn_on_correction,
            )
        # Ne pas rouvrir un panneau déjà affiché : `open_panel` réécrit le champ
        # avec le texte source et obligeait à recliquer le choix, puis à appuyer
        # DEUX fois sur [Appliquer la correction] (retour 05/12).
        self.hud.set_correction_edit_text(replacement, cursor=len(replacement))
        self.hud.set_grammar_enabled(False)
        self.hud.set_transcript(
            replacement,
            0.0,
            f"[Alternative {choice_1_based} proposée — un seul clic sur « Appliquer » suffit]",
        )
        self.injection_logger.log_action(
            "correction_choice_proposed",
            choice_index=choice_1_based,
            text=replacement,
            applied=False,
        )

    def set_pending_correction_text(self, new_text: str) -> None:
        """Met à jour le texte de correction en attente (sans rogner les espaces) et synchronise le miroir d'épellation."""
        if self._correction_open:
            # PAS de .strip() : un espace ajouté à la main dans le champ doit
            # survivre aux resynchronisations suivantes (seuls les retours à la
            # ligne résiduels sont rognés — le champ est monoligne).
            self._pending_correction_text = new_text.strip("\r\n")
            # Tant que la saisie n'est pas validée, les boutons grammaticaux
            # travailleraient sur les anciens segments et écraseraient la saisie.
            last = self.shadow_buffer.last_segment
            dirty = last is not None and (
                self._pending_correction_text.strip() != last.injected_text.strip()
            )
            self.hud.set_grammar_enabled(not dirty)
            # Synchroniser le miroir de la fenêtre d'épellation ouverte depuis la correction
            if self._spelling_mode:
                self.hud.set_spelling_text(self._pending_correction_text)

    def _restore_listening_state(self) -> None:
        """Quitte l'état « transcription GPU » quand la correction s'ouvre.

        Retour terrain 06/12 : ouverte par un clic sur le HUD, la fenêtre de
        correction laissait le témoin sur TRANSCRIBING ; seul le chemin vocal
        remettait l'état à LISTENING. Respecte micro coupé/veille.
        """
        if getattr(self, "is_muted", False) or getattr(self, "is_sleeping", False):
            return
        set_state = getattr(self.hud, "set_state", None)
        if set_state is not None:
            set_state(MicState.LISTENING)

    def _remember_context(self, text: str) -> None:
        """Met à jour la mémoire de contexte après une correction validée."""
        memory = getattr(self, "context_memory", None)
        if memory is not None and text.strip():
            memory.observe(text)

    def _observe_validated(self, text: str) -> None:
        """N'alimente le modèle local que si l'utilisateur a réautorisé ces données."""
        if os.environ.get("PHENIX_USE_VALIDATED_CORRECTIONS", "0") != "1":
            return
        model = getattr(self, "language_model", None)
        if model is not None and text.strip():
            model.observe(text)
        # Une correction validée peut introduire un mot : le mode strict doit
        # le voir immédiatement.
        refresh_strict_lexicon()

    def _consume_pending_count(self) -> int:
        """Récupère le nombre de souffles d'une proposition grammaticale, une fois."""
        count = int(getattr(self, "_pending_correction_count", 1) or 1)
        self._pending_correction_count = 1
        return max(1, count)

    def apply_manual_correction(self, new_text: str) -> None:
        """Applique la correction saisie manuellement dans le champ du volet de correction."""
        cleaned = new_text.strip()
        if cleaned:
            self._pending_correction_text = cleaned
            consume = getattr(self, "_consume_pending_count", None)
            count = consume() if consume is not None else 1
            self._perform_replacement(cleaned, learn=self._learn_on_correction, count=count)
            self._observe_validated(cleaned)
            self._refresh_correction_after_apply()

    def apply_pending_correction(self) -> None:
        """Valide explicitement la correction en attente (proposition dictée ou texte courant du volet)."""
        if not self._correction_open:
            self.hud.set_transcript("[Aucune correction en cours à valider]", 0.0)
            return
        text = self._pending_correction_text.strip()
        if not text:
            last = self.shadow_buffer.last_segment
            text = last.injected_text.strip() if last else ""
        if text:
            consume = getattr(self, "_consume_pending_count", None)
            count = consume() if consume is not None else 1
            self._perform_replacement(text, learn=self._learn_on_correction, count=count)
            self._observe_validated(text)
            self._refresh_correction_after_apply()

    def enter_spelling_mode(self) -> None:
        """Ouvre la fenêtre d'épellation séparée (depuis la correction ou à tout moment).

        - Depuis la correction : champ pré-rempli avec le texte en attente, modifiable ;
          les lettres dictées s'ajoutent, rien n'est inséré avant validation explicite.
        - Hors correction : le texte épelé est inséré directement dans l'éditeur cible.
        """
        if self._spelling_mode:
            return
        self._spelling_mode = True
        self._spelling_casing.reset()  # casse repartie à zéro à chaque entrée
        self._spelling_from_correction = self._correction_open
        # Pas de .strip() ici non plus : un espace ajouté à la main avant
        # d'ouvrir l'épellation doit être conservé dans le pré-rempli.
        prefill = self._pending_correction_text if self._correction_open else ""
        self.hud.show_spelling_window(prefill, from_correction=self._correction_open)
        self.injection_logger.log_action(
            "spelling_mode_entered", from_correction=self._correction_open
        )

    def _exit_spelling_mode(self) -> None:
        """Sortie du mode épellation (voix « Fin épellation » / « Passer en mode dictée » ou ✕)."""
        was_active = self._spelling_mode
        self._spelling_mode = False
        self._spelling_casing.reset()
        self._spelling_from_correction = False
        self.hud.hide_spelling_window()
        if was_active:
            self.injection_logger.log_action("spelling_mode_exited")

    def set_spelling_text_from_ui(self, new_text: str) -> None:
        """Édition manuelle dans la fenêtre d'épellation (depuis la correction) → texte en attente."""
        if self._correction_open:
            # Conservation stricte des espaces saisis à la main (un espace ajouté
            # entre deux mots épelés doit survivre au souffle suivant) ; seuls
            # les retours à la ligne résiduels sont rognés.
            cleaned = new_text.strip("\r\n")
            self._pending_correction_text = cleaned
            self.hud.set_correction_edit_text(cleaned)

    def _restore_correction_target_focus(self) -> None:
        """Redonne le focus au document cible avant d'injecter la correction.

        Sans ça, SendInput écrit dans la fenêtre de correction elle-même : la
        correction « semble enregistrée » et réapparaît comme seul choix quand
        on redit « Corriger ça » (retour terrain 02/12, 09:50:25).
        """
        hwnd = int(getattr(self, "_correction_target_hwnd", 0) or 0)
        if not hwnd:
            return
        try:
            ok = focus_window(hwnd)
            if not ok:
                self.injection_logger.log_action(
                    "focus_restore_failed",
                    hwnd=hwnd,
                    foreground=int(user32.GetForegroundWindow() or 0),
                )
        except Exception as e:
            self.injection_logger.log_action("focus_restore_error", error=repr(e))

    def select_target(self, target: str, occurrence: int = 0) -> None:
        """« Sélectionner X » : sélectionne l'occurrence demandée dans le document cible."""
        self._bind_reader_target()
        spans = self.target_reader.find(target)
        if not spans:
            self.hud.set_transcript(f"[Texte « {target} » introuvable dans la fenêtre cible]", 0.0)
            self.injection_logger.log_action("select_target_not_found", target=target)
            return
        index = max(0, min(occurrence or 1, len(spans)) - 1)
        ok = self.target_reader.select(spans[index])
        self.injection_logger.log_action(
            "select_target", target=target, count=len(spans), selected=index + 1, ok=ok
        )
        self.hud.set_transcript(
            f"[Sélection n°{index + 1}/{len(spans)} : « {spans[index].text} »]", 0.0
        )

    def restore_profile_snapshot(self, name: str) -> None:
        """« Restaurer <nom> » : restaure un snapshot après validation vocale explicite (issue #4)."""
        infos = self.snapshot_manager.list_snapshots()
        if not infos:
            self.hud.set_transcript("[Aucun snapshot de profil disponible]", 0.0)
            return
        wanted = (name or "").strip().casefold()
        if wanted in {"le profil", "profil", "le dernier", "dernier", "ça"}:
            chosen = infos[0]  # list_snapshots renvoie du plus récent au plus ancien
        else:
            chosen = next((info for info in infos if info.name.casefold() == wanted), None)
        if chosen is None:
            self.hud.set_transcript(f"[Snapshot « {name} » introuvable]", 0.0)
            self.injection_logger.log_action("profile_restore_not_found", name=name)
            return
        ok = self.snapshot_manager.restore_snapshot(chosen.name)
        self.injection_logger.log_action("profile_restored", name=chosen.name, ok=ok)
        self.hud.set_transcript(
            f"[Profil restauré depuis « {chosen.name} »]" if ok else "[Restauration échouée]",
            0.0,
        )

    def copy_selection(self) -> None:
        """« Copier » : met le texte sélectionné dans le presse-papier via le thread GUI."""
        self._bind_reader_target()
        text = self.target_reader.selected_text()
        if not text:
            self.hud.set_transcript("[Aucune sélection à copier]", 0.0)
            return
        self.hud.signals.copy_requested.emit(text)
        self.injection_logger.log_action("clipboard_copy_requested", length=len(text))
        self.hud.set_transcript("[Texte sélectionné copié]", 0.0)

    def correct_target(self, target: str, occurrence: int = 0) -> None:
        """« Corriger X » : trouve X dans le document cible et ouvre la correction sur cette plage."""
        helper = getattr(self, "_restore_listening_state", None)
        if helper is not None:
            helper()
        self._bind_reader_target()
        spans = self.target_reader.find(target)
        source = "uia"
        if not spans:
            # Le texte tapé est maintenant lisible : on cherche aussi par
            # sonorité avant de retomber sur le ShadowBuffer.
            approx = getattr(self.target_reader, "find_phonetic", None)
            if approx is not None:
                spans = approx(target)
                if spans:
                    source = "uia-phonetic"
        if not spans:
            # Repli terrain 04/12 : la lecture UIA du document est souvent vide ;
            # X désigne alors un texte déjà dicté, présent dans le ShadowBuffer.
            context, segments = self.shadow_buffer.current_sentence()
            needle = target.strip().casefold()
            # Correspondance sur des mots entiers : « son » ne doit pas être
            # trouvé à l'intérieur de « sont » (retour terrain 05/12).
            exact = re.compile(rf"(?<!\w){re.escape(needle)}(?!\w)", re.IGNORECASE)
            matches = list(exact.finditer(context)) if needle else []
            start = end = -1
            if matches:
                index = max(0, min(occurrence or 1, len(matches)) - 1)
                start, end = matches[index].span()
            match_kind = ""
            if start < 0 and needle:
                # Repli phonétique (05/12) puis approché (06/12) : « Corriger
                # son » trouve « sont », et « vergule » trouve « virgule »
                # même si le mot entendu n'existe pas dans le dictionnaire MFA.
                # Aucun remplacement silencieux : le mot trouvé est affiché.
                for match in _WORD_RE.finditer(context):
                    word = match.group(0)
                    if are_homophones(word, target.strip()):
                        match_kind = "phonetic"
                    elif similar_sounding(word, target.strip()):
                        match_kind = "approx"
                    if match_kind:
                        start, end = match.span()
                        break
            if start >= 0:
                if end < 0:
                    end = start + len(needle)
                restore = getattr(self, "_restore_correction_target_focus", None)
                if restore is not None:
                    restore()
                count, prefix, suffix = _tail_replacement(segments, start, end, context[start:end])
                found_text = context[start:end]
                # On mémorise la queue exacte qui sera effacée, pas la phrase
                # entière : sinon « Corriger X » duplique le début du message.
                self._shadow_correction = (count, prefix, suffix)
                self._correction_open = True
                self._pending_correction_text = found_text
                self.hud.show_correction_panel(
                    found_text, [], learn_enabled=self._learn_on_correction
                )
                self.injection_logger.log_action(
                    "correction_target_found",
                    target=target,
                    found=found_text,
                    count=count,
                    source=f"shadow-{match_kind}" if match_kind else "shadow",
                )
                if match_kind:
                    label = "phonétique" if match_kind == "phonetic" else "approchée"
                    message = f"[Recherche {label} : « {target} » → « {found_text} » — {count} souffle(s)]"
                else:
                    message = f"[Trouvé dans le texte dicté — {count} souffle(s)]"
                self.hud.set_transcript(message, 0.0)
                return
            self.hud.set_transcript(f"[Texte « {target} » introuvable]", 0.0)
            self.injection_logger.log_action("correction_target_not_found", target=target)
            return
        index = max(0, min(occurrence or 1, len(spans)) - 1)
        span = spans[index]
        self.target_reader.select(span)
        self._uia_correction_span = span
        self._correction_open = True
        self._pending_correction_text = span.text
        self.hud.show_correction_panel(span.text, [], learn_enabled=self._learn_on_correction)
        self.injection_logger.log_action(
            "correction_target_found",
            target=target,
            count=len(spans),
            selected=index + 1,
            source=source,
        )
        if len(spans) > 1:
            self.hud.set_transcript(
                f"[{len(spans)} occurrences — sélection n°{index + 1}; dites « occurrence N » pour une autre]",
                0.0,
            )

    def _perform_replacement(self, new_text: str, learn: bool, count: int = 1) -> None:
        """Remplace le dernier souffle dans la fenêtre cible et enregistre l'échantillon si `learn` est actif."""
        # Toutes les branches (ShadowBuffer, UIA, souffle simple) écrivent via
        # SendInput : le focus doit TOUJOURS être rendu au document avant.
        restore = getattr(self, "_restore_correction_target_focus", None)
        if restore is not None:
            restore()
        remember = getattr(self, "_remember_context", None)
        if remember is not None:
            remember(new_text)
        shadow = getattr(self, "_shadow_correction", None)
        if shadow is not None:
            count, prefix, suffix = shadow
            corrected = prefix + new_text + suffix
            self.shadow_buffer.replace_last_n(corrected, count, discard_audio=False)
            self._shadow_correction = None
            self.injection_logger.log_action(
                "shadow_correction_applied", count=count, text=new_text
            )
            self._close_correction_bar()
            self.hud.set_transcript(new_text, 0.0, "[Correction appliquée au texte dicté]")
            return
        span = getattr(self, "_uia_correction_span", None)
        if span is not None:
            # Correction d'une plage arbitraire du document (issue #25) : on ne
            # touche pas au ShadowBuffer, la source est le texte cible UIA.
            ok = self.target_reader.replace(span, new_text)
            self._uia_correction_span = None
            self.injection_logger.log_action("uia_replacement_applied", ok=ok, text=new_text)
            self._close_correction_bar()
            self.hud.set_transcript(new_text, 0.0, "[Correction appliquée dans le document]")
            return
        # Le focus a déjà été restauré en entrée de méthode.
        self.hud.hide_symbol_choice()
        if count > 1:
            # Correction grammaticale portant sur plusieurs souffles : on
            # remplace exactement ce nombre de souffles (retour 06/12).
            old_segs, _ = self.shadow_buffer.replace_last_n(
                new_text, count, discard_audio=not learn
            )
            old_seg = old_segs[0] if old_segs else None
        else:
            old_seg, _ = self.shadow_buffer.replace_last(new_text, discard_audio=not learn)
        self._close_correction_bar()

        # Classification de la correction : règle de texte (ponctuation/casse/
        # espaces uniquement) vs erreur de reconnaissance audio. Une correction
        # de texte ne doit JAMAIS polluer l'apprentissage audio (LoRA).
        textual = old_seg is not None and is_textual_only_correction(
            old_seg.injected_text, new_text
        )

        if textual and learn:
            # Règle de texte validée : tracée dans le journal SANS échantillon WAV.
            self._save_learned_correction_sample(
                None, old_seg.injected_text, new_text, kind="textual"
            )
            mode_tag = "✏️ Corrigé — règle texte (pas d'apprentissage audio)"
        elif textual:
            mode_tag = "🛡️ Corrigé SANS apprendre (règle texte)"
        elif old_seg is not None and learn and old_seg.audio_pcm is not None:
            # Snapshot PUIS sauvegarde dans le même thread (ordre garanti),
            # sans bloquer le thread GUI (issue #12).
            executor = getattr(self, "profile_executor", None)
            if executor is not None:
                executor.submit(
                    self._snapshot_then_save,
                    old_seg.audio_pcm,
                    old_seg.raw_text,
                    new_text,
                )
            else:
                self._snapshot_then_save(old_seg.audio_pcm, old_seg.raw_text, new_text)
            mode_tag = "🧠 Corrigé & Appris pour LoRA"
        else:
            mode_tag = "🛡️ Corrigé SANS apprendre (Audio écarté)"

        self.hud.set_transcript(new_text, 0.0, f"[{mode_tag}]")

    def oups_scratch_without_learning(self) -> None:
        """Efface immédiatement le dernier souffle et détruit son audio (protection anti-dérive)."""
        self._close_correction_bar()
        self.hud.hide_symbol_choice()
        erased = self.shadow_buffer.scratch_last(discard_audio=True)
        if erased is not None:
            self.hud.set_transcript(
                "[Souffle effacé — Audio détruit (« Annuler sans apprendre »)]", 0.0
            )

    def replay_last_segment(self) -> None:
        """« Écouter le segment » : rejoue l'audio du souffle à corriger, micro coupé pendant la lecture."""
        seg = self.shadow_buffer.last_segment
        if seg is None or seg.audio_pcm is None:
            self.hud.set_transcript("[Aucun audio disponible pour ce segment]", 0.0)
            self.injection_logger.log_action("replay_unavailable", has_segment=seg is not None)
            return
        self.capture.set_paused(True)
        duration_ms = int(len(seg.audio_pcm) / 16000.0 * 1000.0)
        try:
            sd.play(seg.audio_pcm, samplerate=16000)
        except Exception as e:
            self.capture.set_paused(False)
            self.injection_logger.log_action("replay_failed", error=repr(e))
            return
        self.injection_logger.log_action("replay_started", duration_ms=duration_ms)
        # QTimer vit dans le thread GUI (le clic sur le bouton aussi) : on
        # rallie le micro après la lecture, sans bloquer l'interface.
        QTimer.singleShot(max(100, duration_ms + 150), self._resume_after_replay)

    def _resume_after_replay(self) -> None:
        """Réactive la capture après « Écouter le segment », sauf si l'utilisateur a coupé/mis en veille."""
        if not self.is_muted and not self.is_sleeping:
            self.capture.set_paused(False)
        self.injection_logger.log_action("replay_finished")

    def _close_correction_bar(self) -> None:
        """Ferme la fenêtre de correction (et la fenêtre d'épellation si elle en dépendait) sans rien injecter."""
        helper = getattr(self, "_restore_listening_state", None)
        if helper is not None:
            helper()
        if self._correction_open:
            self._correction_open = False
            self._pending_correction_text = ""
            self._pending_correction_count = 1
            self._uia_correction_span = None
            self._shadow_correction = None
            # Le HWND lié pour la correction ne doit pas survivre au retour à
            # la dictée : ControlFromHandle sur une fenêtre Chromium peut bloquer.
            reader = getattr(self, "target_reader", None)
            if reader is not None and hasattr(reader, "target_hwnd"):
                reader.target_hwnd = 0
            self.hud.hide_correction_panel()
            # La fenêtre d'épellation ouverte DEPUIS la correction perd son contexte : on la ferme aussi.
            if self._spelling_from_correction:
                self._exit_spelling_mode()

    def _snapshot_then_save(self, audio_pcm, heard_text: str, corrected_text: str) -> None:
        """Snapshots AVANT l'apprentissage : ordre anti-dérive, exécuté hors thread GUI."""
        self.snapshot_manager.create_snapshot("avant_correction")
        self._save_learned_correction_sample(audio_pcm, heard_text, corrected_text, kind="acoustic")

    def _save_learned_correction_sample(
        self,
        audio_pcm: np.ndarray | None,
        heard_text: str,
        corrected_text: str,
        kind: str = "acoustic",
    ) -> None:
        """Enregistre le couple (Audio WAV, Texte corrigé) validé pour le futur Fine-Tuning LoRA.

        `kind="textual"` : correction de règle de texte (ponctuation/casse/espace)
        — journalisée pour diagnostic SANS échantillon audio (`audio_pcm=None`),
        afin de ne jamais polluer l'apprentissage acoustique.

        Retour 08/12 : l'utilisateur ne veut plus qu'aucune correction validée
        avec le système actuel alimente le futur fine-tuning. Il faut réautoriser
        explicitement avec `PHENIX_USE_VALIDATED_CORRECTIONS=1`.
        """
        if os.environ.get("PHENIX_USE_VALIDATED_CORRECTIONS", "0") != "1":
            return
        try:
            out_dir = Path("user_data/corrections_learned")
            out_dir.mkdir(parents=True, exist_ok=True)
            ts = time.strftime("%Y%m%d_%H%M%S")
            wav_path: Path | None = None
            if audio_pcm is not None:
                wav_path = out_dir / f"corr_{ts}.wav"
                pcm16 = np.clip(audio_pcm * 32767.0, -32768, 32767).astype(np.int16)
                with wave.open(str(wav_path), "wb") as wf:
                    wf.setnchannels(1)
                    wf.setsampwidth(2)
                    wf.setframerate(16000)
                    wf.writeframes(pcm16.tobytes())

            with open(out_dir / "corrections_log.jsonl", "a", encoding="utf-8") as f:
                f.write(
                    json.dumps(
                        {
                            "timestamp": ts,
                            "wav": str(wav_path) if wav_path is not None else None,
                            "heard_text": heard_text,
                            "corrected_text": corrected_text,
                            "kind": kind,
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )
        except (OSError, TypeError, ValueError):
            # L'apprentissage ne doit jamais casser la correction.
            pass
