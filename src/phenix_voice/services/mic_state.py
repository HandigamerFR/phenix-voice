"""Service d'état micro/veille extrait du contrôleur (issue #18)."""

from __future__ import annotations

from typing import Any

from phenix_voice.ui.hud import MicState


class MicStateMixin:
    """Méthodes de contrôle du micro et de la veille (mixin sans état propre)."""

    def _normalize_source_arg(self, source_or_checked: Any = "ui") -> str:
        """Convertit l'argument reçu d'un slot Qt (`bool`) ou d'un raccourci (`str`) en identifiant de source."""
        # QPushButton.clicked(bool) passe False/True ; hotkeys peut passer "hotkey"
        if isinstance(source_or_checked, bool):
            return "ui"
        if isinstance(source_or_checked, str):
            return source_or_checked
        return "ui"

    def toggle_mute(self, source_or_checked: Any = "ui", **details) -> None:
        """Allume ou coupe totalement le micro (F8, bouton HUD, ou autre)."""
        # hotkeys envoie source="hotkey" en mot-clé : il atterrit dans
        # **details (le paramètre s'appelle source_or_checked). Sans ce
        # retrait, log_action recevait source en double -> TypeError ->
        # le fallback du listener rappelait on_toggle_mute() et la seconde
        # bascule annulait la premiere : F8 n'avait aucun effet (19/11).
        source = self._normalize_source_arg(details.pop("source", source_or_checked))
        if self.engine is None:
            self.injection_logger.log_action(
                "mic_toggle_ignored", source=source, reason="engine_not_ready", **details
            )
            return
        prev_muted = self.is_muted
        self.is_muted = not self.is_muted
        if self.is_muted:
            self.capture.set_paused(True)
            self.hud.set_state(MicState.MUTED)
        else:
            self.is_sleeping = False
            self.capture.set_paused(False)
            self.processor.reset_context()
            self.hud.set_state(MicState.LISTENING)
        self.injection_logger.log_action(
            "mic_state_changed",
            source=source,
            previous_muted=prev_muted,
            muted=self.is_muted,
            sleeping=self.is_sleeping,
            **details,
        )

    def mute_mic_completely(self, source: str = "voice") -> None:
        """Coupe totalement le micro (ex. commande vocale « Couper Phénix »)."""
        if self.engine is None:
            self.injection_logger.log_action(
                "mic_mute_ignored", source=source, reason="engine_not_ready"
            )
            return
        prev_muted = self.is_muted
        self.is_muted = True
        self.capture.set_paused(True)
        self.hud.set_state(MicState.MUTED)
        self.injection_logger.log_action(
            "mic_state_changed",
            source=source,
            previous_muted=prev_muted,
            muted=True,
            sleeping=self.is_sleeping,
            via="voice_command",
        )

    def set_sleep_state(
        self,
        sleeping: bool,
        source: str = "voice",
        previous_sleeping: bool | None = None,
        previous_muted: bool | None = None,
        **details: Any,
    ) -> None:
        """Transition unique vers la veille/l'écoute : état, HUD et journal en un seul endroit."""
        old_sleeping = self.is_sleeping if previous_sleeping is None else previous_sleeping
        old_muted = self.is_muted if previous_muted is None else previous_muted
        self.is_sleeping = sleeping
        if sleeping:
            self._exit_spelling_mode()
            self.hud.set_state(MicState.SLEEPING)
        else:
            self.processor.reset_context()
            self.hud.set_state(MicState.LISTENING)
        self.injection_logger.log_action(
            "sleep_state_changed",
            source=source,
            previous_sleeping=old_sleeping,
            sleeping=sleeping,
            previous_muted=old_muted,
            muted=self.is_muted,
            **details,
        )

    def toggle_sleep(self, source_or_checked: Any = "ui", **details) -> None:
        """Bascule entre Écoute Active et Veille vocale (« Phénix repos » / F9)."""
        # Même retrait que toggle_mute : source="hotkey" vient de hotkeys.py
        # via **details et ferait doublon avec le mot-clé source du log (F9).
        source = self._normalize_source_arg(details.pop("source", source_or_checked))
        if self.engine is None:
            self.injection_logger.log_action(
                "sleep_toggle_ignored", source=source, reason="engine_not_ready", **details
            )
            return
        was_muted = self.is_muted
        if was_muted:
            # Si le micro était coupé, F9 le passe en veille vocale.
            self.is_muted = False
            self.capture.set_paused(False)
        target = True if was_muted else not self.is_sleeping
        self.set_sleep_state(
            target,
            source,
            previous_sleeping=self.is_sleeping,
            previous_muted=was_muted,
            **details,
        )

    def _on_speech_state_change(self, speaking: bool) -> None:
        """Met à jour l'indicateur visuel du HUD (`SPEAKING` / `LISTENING`) selon l'état du VAD."""
        if self.engine is None or not self._running or self.is_muted or self.is_sleeping:
            return
        if speaking:
            self.hud.set_state(MicState.SPEAKING)
        else:
            self.hud.set_state(MicState.LISTENING)
