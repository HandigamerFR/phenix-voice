"""Shadow Buffer (Tampon Mémoire Synchronisé) et sélecteur/remplaceur direct.

Permet à Phénix Voice d'écrire, de sélectionner un mot (« Sélectionner [X] ») et de remplacer
le dernier souffle ou un mot (« Corriger ça », « Choisir 1/2/3 ») directement dans 100 % des
fenêtres, sans jamais ouvrir de boîte de dictée intermédiaire. L'envoi des touches est
délégué au backend système (`os_control.plateforme` : Windows SendInput, macOS CGEvent).
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable
import numpy as np

from phenix_voice.os_control.plateforme import backend_systeme

# Constante de typographie partagée (postprocess/coherence n'importe PAS
# os_control : aucun import circulaire).
from phenix_voice.postprocess.coherence import NO_SPACE_BEFORE


@dataclass
class ShadowSegment:
    """Représente un souffle dicté et injecté dans la fenêtre active."""

    injected_text: str
    raw_text: str
    backspace_count: int
    alternatives: list[str] = field(default_factory=list)
    alternative_origins: list[str] = field(default_factory=list)
    audio_pcm: np.ndarray | None = None


class ShadowBuffer:
    """Conserve en mémoire vive les derniers souffles dictés avec leurs alternatives et leur audio."""

    def __init__(
        self,
        max_segments: int = 25,
        action_logger: Callable[..., Any] | None = None,
    ) -> None:
        """Initialise la file tournante des `max_segments` derniers souffles injectés."""
        self._segments: deque[ShadowSegment] = deque(maxlen=max_segments)
        self._active_selection_len: int = 0
        self._action_logger = action_logger

    def _log_action(self, action: str, **details) -> None:
        """Journalise une opération d'injection sans jamais lever d'exception."""
        if self._action_logger:
            try:
                self._action_logger(action, **details)
            except Exception:
                pass

    @property
    def last_segment(self) -> ShadowSegment | None:
        """Dernier souffle injecté encore présent dans le tampon, ou `None`."""
        return self._segments[-1] if self._segments else None

    def recent_text(self, count: int = 3) -> str:
        """Texte des `count` derniers souffles concaténé (hérité ; remplacé par `recent_context`)."""
        return "".join(seg.injected_text for seg in list(self._segments)[-count:])

    def recent_context(self, max_chars: int = 400) -> str:
        """Texte de la phrase en cours, remonté depuis le dernier souffle.

        On s'arrête à la première fin de phrase rencontrée (`. ! ? …` ou saut
        de ligne) — quelle que soit la distance en nombre de souffles — ou au
        plafond `max_chars`. Aucun nombre de souffles n'est figé : une phrase
        courte donne peu de segments, une longue en donne autant que nécessaire.
        """
        parts: list[str] = []
        total = 0
        for idx, seg in enumerate(reversed(self._segments)):
            text = seg.injected_text
            if not text:
                continue
            # Un segment se terminant par une ponctuation forte clôt la phrase
            # en cours : on l'inclut s'il est le dernier, sinon on s'arrête
            # AVANT lui (il appartient à la phrase précédente).
            if idx > 0 and text.rstrip().endswith((".", "!", "?", "…", "\n")):
                break
            parts.append(text)
            total += len(text)
            if total >= max_chars:
                break
        context = "".join(reversed(parts))
        if len(context) > max_chars:
            context = context[-max_chars:]
            first_space = context.find(" ")
            if first_space != -1:
                context = context[first_space + 1 :]
        return context

    def clear_context(self) -> None:
        """Appelé lorsque l'utilisateur clique ailleurs à la souris."""
        self._active_selection_len = 0

    def inject_and_record(
        self,
        text_to_inject: str,
        raw_text: str,
        alternatives: list[str] | None = None,
        audio_pcm: np.ndarray | None = None,
        alternative_origins: list[str] | None = None,
    ) -> ShadowSegment | None:
        """Injecte `text_to_inject` dans la fenêtre active et l'enregistre dans le Shadow Buffer."""
        if not text_to_inject:
            return None

        bs_count, send_stats = self._send_text(text_to_inject)
        final_alternatives = list(alternatives or [])
        origins = list(alternative_origins or [])
        self._log_action(
            "inject_text",
            text=text_to_inject,
            raw_text=raw_text,
            backspace_equiv=bs_count,
            alternatives=final_alternatives,
            origins=origins,
            **send_stats,
        )
        seg = ShadowSegment(
            injected_text=text_to_inject,
            raw_text=raw_text,
            backspace_count=bs_count,
            alternatives=final_alternatives,
            alternative_origins=origins,
            audio_pcm=audio_pcm,
        )
        self._segments.append(seg)
        self._active_selection_len = 0
        return seg

    def scratch_last(self, discard_audio: bool = True) -> ShadowSegment | None:
        """Efface le dernier segment injecté dans la fenêtre active via VK_BACK."""
        if not self._segments:
            self._log_action("scratch_last", result="no_segment")
            return None
        seg = self._segments.pop()
        bs_stats = (
            self._send_backspaces(seg.backspace_count)
            if seg.backspace_count > 0
            else self._send_backspaces(0)
        )
        self._log_action(
            "scratch_last",
            result="erased",
            erased_text=seg.injected_text,
            discard_audio=discard_audio,
            **bs_stats,
        )
        if discard_audio:
            seg.audio_pcm = None
        self._active_selection_len = 0
        return seg

    def replace_last(
        self,
        new_text: str,
        discard_audio: bool = False,
    ) -> tuple[ShadowSegment | None, ShadowSegment | None]:
        """Remplace le dernier segment dicté par `new_text` directement dans la fenêtre active.
        Retourne `(ancien_segment, nouveau_segment)`.
        """
        if not self._segments:
            self._log_action("replace_last", result="no_prior_segment", new_text=new_text)
            new_seg = self.inject_and_record(new_text, raw_text=new_text)
            return None, new_seg

        old_seg = self._segments.pop()
        bs_stats = (
            self._send_backspaces(old_seg.backspace_count)
            if old_seg.backspace_count > 0
            else self._send_backspaces(0)
        )
        self._log_action(
            "replace_last_backspace",
            erased_text=old_seg.injected_text,
            **bs_stats,
        )

        # Préserver l'espace initial si l'ancien segment commençait par une espace,
        # SAUF si le nouveau texte commence par un signe (« ,il y a encore… ») :
        # on ne force jamais d'espace devant la ponctuation (typographie partagée
        # avec `adapt_chunk_to_context` via `NO_SPACE_BEFORE`).
        formatted_new = new_text
        if (
            old_seg.injected_text.startswith(" ")
            and not formatted_new.startswith(" ")
            and not formatted_new.startswith("\n")
            and formatted_new[:1] not in NO_SPACE_BEFORE
        ):
            formatted_new = " " + formatted_new

        new_bs, send_stats = self._send_text(formatted_new)
        self._log_action(
            "replace_last_inject",
            text=formatted_new,
            raw_text=new_text,
            backspace_equiv=new_bs,
            **send_stats,
        )
        new_seg = ShadowSegment(
            injected_text=formatted_new,
            raw_text=new_text,
            backspace_count=new_bs,
            alternatives=[],
            audio_pcm=None if discard_audio else old_seg.audio_pcm,
        )
        self._segments.append(new_seg)
        if discard_audio:
            old_seg.audio_pcm = None
        return old_seg, new_seg

    def select_word_in_last_segments(self, target_word: str) -> bool:
        """Recherche `target_word` dans le texte récemment dicté et le sélectionne dans la fenêtre
        active via des déplacements curseur (`Left` puis `Shift + Left`).
        """
        target_clean = target_word.strip().lower()
        if not target_clean or not self._segments:
            self._log_action("select_word", target=target_word, result="no_match_or_context")
            return False

        # Reconstruire la chaîne récente sur la ligne courante (sans traverser un saut de ligne)
        full_recent = "".join(s.injected_text for s in self._segments)
        last_nl = full_recent.rfind("\n")
        current_line = full_recent[last_nl + 1 :] if last_nl != -1 else full_recent

        idx = current_line.lower().rfind(target_clean)
        if idx == -1:
            self._log_action("select_word", target=target_word, result="not_found")
            return False

        chars_from_end_to_word_end = len(current_line) - (idx + len(target_clean))
        word_len = len(target_clean)

        # Reculer jusqu'à la fin du mot cible, puis Maj + Gauche sur sa longueur.
        send_stats = backend_systeme().selectionner_vers_gauche(
            chars_from_end_to_word_end, word_len
        )
        self._active_selection_len = word_len
        self._log_action(
            "select_word",
            target=target_word,
            result="ok",
            left_moves_to_end=chars_from_end_to_word_end,
            shift_left_count=word_len,
            **send_stats,
        )
        return True

    def press_enter_key(self) -> None:
        """Envoie une pression franche sur la touche Entrée.

        Réutilise :meth:`_send_text` pour bénéficier du choix automatique de chemin
        (Bloc-notes Win11 : VK_RETURN envoyé en messages, sinon SendInput).
        """
        _bs_count, send_stats = self._send_text("\n")
        self._log_action("press_enter", **send_stats)
        self._segments.append(
            ShadowSegment(
                injected_text="\n",
                raw_text="Presser Entrée",
                backspace_count=1,
            )
        )

    @staticmethod
    def _text_send_stats(text: str) -> dict:
        """Construit les métriques de diagnostic sur le texte injecté (longueur, dernier point de code UTF-16)."""
        stats: dict = {"char_count": len(text), "newline_count": text.count("\n")}
        if not text:
            return stats
        last = text[-1]
        stats["last_char"] = last
        stats["last_char_codepoint"] = f"U+{ord(last):04X}"
        try:
            stats["last_char_utf16_units"] = len(last.encode("utf-16-le")) // 2
        except Exception:
            pass
        return stats

    @classmethod
    def _send_text(cls, text: str) -> tuple[int, dict]:
        """Injecte `text` dans l'application active via le backend système."""
        # Nombre de retours arrière nécessaires pour annuler l'injection :
        # chaque caractère non-\\r vaut 1 (le '\\n' est envoyé comme une seule Entrée).
        bs_count = sum(1 for ch in text if ch != "\r")
        send_stats = backend_systeme().envoyer_texte(text)
        send_stats.update(cls._text_send_stats(text))
        return bs_count, send_stats

    @classmethod
    def _send_backspaces(cls, count: int) -> dict:
        """Envoie `count` retours arrière par le même chemin que `_send_text`."""
        if count <= 0:
            return {
                "events_requested": 0,
                "events_inserted": 0,
                "send_ok": True,
                "batch_count": 0,
                "batch_results": [],
                "backspace_count": count,
                "send_path": "none",
            }
        send_stats = backend_systeme().envoyer_retours_arriere(count)
        send_stats["backspace_count"] = count
        return send_stats
