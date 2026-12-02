"""Lecture du texte de la fenêtre cible via UI Automation (issue #25, prototype lecture seule).

But : connaître le **caractère précédant le curseur** dans le document réel,
y compris ce que l'utilisateur a tapé lui-même — chose impossible avec nos
seules règles sur le texte dicté. Aucun OCR, aucun réseau, aucune modification
du document. Une interface abstraite garde le portage Linux/macOS possible.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class TargetText:
    """Extrait borné du texte cible et position du curseur (`-1` si inconnue)."""

    text: str
    caret: int
    window: str


class TargetTextReader(Protocol):
    """Interface commune : `read() -> TargetText | None`."""

    def read(self) -> TargetText | None: ...


class NoOpTargetReader:
    """Implémentation par défaut : aucune dépendance UI, aucune lecture."""

    def read(self) -> TargetText | None:
        """Retourne toujours `None`."""
        return None


class UIAReader:
    """Lecture via `uiautomation` (Windows, chargé paresseusement)."""

    def read(self) -> TargetText | None:
        """Lit la valeur du contrôle focalisé ; retourne `None` si indisponible."""
        try:
            import uiautomation
        except ImportError:
            return None
        try:
            control = uiautomation.GetFocusedControl()
            if control is None:
                return None
            text = ""
            try:
                text = str(control.GetValuePattern().Value or "")
            except Exception:
                pass
            if not text:
                try:
                    text = str(control.GetTextPattern().DocumentRange.GetText(-1) or "")
                except Exception:
                    pass
            if not text:
                return None
            caret = -1
            # Le curseur exact nécessite un TextRange ; en prototype on se
            # contente de la fin de texte (le cas usuel de la dictée).
            try:
                if control.GetTextPattern().GetSelection():
                    caret = len(text)
            except Exception:
                pass
            window = str(getattr(control, "Name", "") or "")
            return TargetText(text=text[-400:], caret=min(caret, len(text)), window=window)
        except Exception:
            return None


def build_target_reader(enabled: bool | None = None) -> TargetTextReader:
    """Retourne le lecteur actif, désactivable avec `PHENIX_UIA=0`."""
    if enabled is False or os.environ.get("PHENIX_UIA", "1") == "0":
        return NoOpTargetReader()
    try:
        import uiautomation  # noqa: F401  -- test de disponibilité
    except ImportError:
        return NoOpTargetReader()
    return UIAReader()
