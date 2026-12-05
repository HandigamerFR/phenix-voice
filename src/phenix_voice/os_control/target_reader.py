"""Lecture du texte de la fenêtre cible via UI Automation (issue #25, prototype lecture seule).

But : connaître le **caractère précédant le curseur** dans le document réel,
y compris ce que l'utilisateur a tapé lui-même — chose impossible avec nos
seules règles sur le texte dicté. Aucun OCR, aucun réseau, aucune modification
du document. Une interface abstraite garde le portage Linux/macOS possible.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True)
class Span:
    """Plage de caractères `(début, fin)` dans le document cible."""

    start: int
    end: int
    text: str


@dataclass(frozen=True)
class TargetText:
    """Extrait borné du texte cible et position du curseur (`-1` si inconnue)."""

    text: str
    caret: int
    window: str


class TargetTextReader(Protocol):
    """Interface commune : lecture, recherche d'occurrences et remplacement validé."""

    def read(self) -> TargetText | None: ...

    def find(self, text: str) -> list[Span]: ...

    def select(self, span: Span) -> bool: ...

    def selected_text(self) -> str: ...

    def replace(self, span: Span, new_text: str) -> bool: ...


class NoOpTargetReader:
    """Implémentation par défaut : aucune dépendance UI, aucune lecture."""

    target_hwnd = 0
    last_diagnostic = "uia-desactive"

    def read(self) -> TargetText | None:
        """Retourne toujours `None`."""
        return None

    def find(self, text: str) -> list[Span]:
        """Aucune occurrence sans UI."""
        return []

    def select(self, span: Span) -> bool:
        """Sélection impossible sans UI."""
        return False

    def selected_text(self) -> str:
        """Aucune sélection sans UI."""
        return ""

    def replace(self, span: Span, new_text: str) -> bool:
        """Remplacement impossible sans UI."""
        return False


class UIAReader:
    """Lecture via `uiautomation` (Windows, chargé paresseusement)."""

    def __init__(self) -> None:
        self.target_hwnd = 0  # HWND mémorisé lors de l'ouverture de la correction
        self.last_diagnostic = "uia-non-appele"  # pour le journal, jamais le texte lui-même

    def _control(self) -> Any | None:
        """Trouve le contrôle qui contient réellement le texte du document cible.

        La racine fenêtre (Scintilla/Notepad++, Chrome_WidgetWin_1) n'expose
        presque jamais ValuePattern : il faut descendre vers un enfant `Edit` ou
        `Document`. On garde la racine en repli pour les applications simples.
        """
        try:
            import uiautomation
        except ImportError:
            self.last_diagnostic = "uia-indisponible"
            return None
        root: Any | None = None
        if self.target_hwnd:
            try:
                root = uiautomation.ControlFromHandle(self.target_hwnd)
            except Exception:
                root = None
        if root is None:
            try:
                root = uiautomation.GetFocusedControl()
            except Exception:
                root = None
        if root is None:
            self.last_diagnostic = "controle-introuvable"
            return None
        # Descente limitée : au-delà de 6 niveaux, le coût UIA devient prohibitif.
        try:

            def is_document(candidate: Any, _depth: int) -> bool:
                control_type = getattr(candidate, "ControlType", None)
                return control_type in (
                    uiautomation.ControlType.EditControl,
                    uiautomation.ControlType.DocumentControl,
                )

            child = uiautomation.FindControl(root, is_document, maxDepth=6)
        except Exception:
            child = None
        if child is not None and self._full_text(child):
            self.last_diagnostic = "descendant-avec-texte"
            return child
        if self._full_text(root):
            self.last_diagnostic = "racine-avec-texte"
            return root
        self.last_diagnostic = f"vide:{getattr(root, 'ClassName', '?')}"
        return root

    @staticmethod
    def _full_text(control: Any) -> str:
        """Lit le texte via ValuePattern, TextPattern ou le pont LegacyIAccessible (MSAA)."""
        try:
            text = str(control.GetValuePattern().Value or "")
            if text:
                return text
        except (AttributeError, RuntimeError, TypeError):
            pass
        try:
            text = str(control.GetTextPattern().DocumentRange.GetText(-1) or "")
            if text:
                return text
        except Exception:
            pass
        # Scintilla (Notepad++) expose souvent son texte uniquement via MSAA.
        try:
            return str(control.GetLegacyIAccessiblePattern().Value or "")
        except Exception:
            return ""

    def read(self) -> TargetText | None:
        """Lit la valeur du contrôle cible ; retourne `None` si indisponible."""
        control = self._control()
        if control is None:
            return None
        try:
            text = self._full_text(control)
            if not text:
                return None
            caret = len(text)  # repli : curseur en fin de texte (cas usuel)
            try:
                pattern = control.GetTextPattern()
                ranges = pattern.GetSelection()
                if ranges:
                    selected = str(ranges[0].GetText(-1) or "")
                    # Le texte après la sélection est suffixe du document : on
                    # en déduit la position du curseur sans API propriétaire.
                    if selected and text.endswith(selected):
                        caret = len(text) - len(selected)
                    elif not selected:
                        caret = len(text)
            except (AttributeError, RuntimeError, TypeError):
                pass
            # On ne renvoie que les 400 caractères AVANT le curseur : c'est le
            # seul contexte utile à la typographie et au prompt Whisper.
            excerpt = text[max(0, caret - 400) : caret]
            window = str(getattr(control, "Name", "") or "")
            return TargetText(text=excerpt, caret=len(excerpt), window=window)
        except Exception:
            return None

    def find(self, text: str) -> list[Span]:
        """Trouve toutes les occurrences (insensibles à la casse), plafonnées à 50."""
        if not text or not text.strip():
            return []
        control = self._control()
        if control is None:
            return []
        full = self._full_text(control)
        needle = text.strip().casefold()
        haystack = full.casefold()
        spans: list[Span] = []
        start = 0
        while len(spans) < 50:
            idx = haystack.find(needle, start)
            if idx < 0:
                break
            spans.append(Span(idx, idx + len(needle), full[idx : idx + len(needle)]))
            start = idx + max(1, len(needle))
        return spans

    def select(self, span: Span) -> bool:
        """Sélectionne l'occurrence dans le document via TextPattern."""
        control = self._control()
        if control is None:
            return False
        try:
            full = self._full_text(control)
            index = full[: span.start].casefold().count(span.text.casefold())
            pattern = control.GetTextPattern()
            current = pattern.DocumentRange.FindText(span.text, False, True)
            for _ in range(index):
                if current is None:
                    return False
                current = current.FindText(span.text, False, True)
            return bool(current is not None and current.Select())
        except Exception:
            return False

    def selected_text(self) -> str:
        """Texte actuellement sélectionné dans le document cible."""
        control = self._control()
        if control is None:
            return ""
        try:
            ranges = control.GetTextPattern().GetSelection()
            return ranges[0].GetText(-1) if ranges else ""
        except Exception:
            return ""

    def replace(self, span: Span, new_text: str) -> bool:
        """Remplace la plage par `new_text` via ValuePattern (prototype : texte brut)."""
        control = self._control()
        if control is None:
            return False
        try:
            full = self._full_text(control)
            updated = full[: span.start] + new_text + full[span.end :]
            return bool(control.GetValuePattern().SetValue(updated))
        except Exception:
            return False


def build_target_reader(enabled: bool | None = None) -> TargetTextReader:
    """Retourne le lecteur actif, désactivable avec `PHENIX_UIA=0`."""
    if enabled is False or os.environ.get("PHENIX_UIA", "1") == "0":
        return NoOpTargetReader()
    try:
        import uiautomation  # noqa: F401  -- test de disponibilité
    except ImportError:
        return NoOpTargetReader()
    return UIAReader()
