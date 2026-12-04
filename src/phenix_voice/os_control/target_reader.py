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

    def _control(self) -> Any | None:
        """Préfère le contrôle du document cible au contrôle focalisé (souvent le HUD)."""
        try:
            import uiautomation
        except ImportError:
            return None
        if self.target_hwnd:
            try:
                control = uiautomation.ControlFromHandle(self.target_hwnd)
                if control is not None:
                    return control
            except Exception:
                pass
        try:
            return uiautomation.GetFocusedControl()
        except Exception:
            return None
    @staticmethod
    def _full_text(control: Any) -> str:
        """Lit le texte complet du contrôle via ValuePattern, puis TextPattern."""
        try:
            text = str(control.GetValuePattern().Value or "")
            if text:
                return text
        except (AttributeError, RuntimeError):
            pass
        try:
            return str(control.GetTextPattern().DocumentRange.GetText(-1) or "")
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
            caret = -1
            # Le curseur exact nécessite un TextRange ; en prototype on se
            # contente de la fin de texte (le cas usuel de la dictée).
            try:
                if control.GetTextPattern().GetSelection():
                    caret = len(text)
            except (AttributeError, RuntimeError):
                pass
            window = str(getattr(control, "Name", "") or "")
            return TargetText(text=text[-400:], caret=min(caret, len(text)), window=window)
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
