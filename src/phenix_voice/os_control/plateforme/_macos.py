"""Backend macOS : injection clavier Quartz (CGEvent), application active (AppKit), HUD non activable.

Autorisations macOS (Réglages Système > Confidentialité et sécurité), accordées
au programme qui lance Python (Terminal, iTerm, VS Code…) :

* **Accessibilité** : poster des événements clavier dans les autres applications ;
* **Surveillance de l'entrée** : écouter F8/F9 et les clics (pynput) ;
* **Microphone** : demandé par macOS à la première capture.

Sans Accessibilité, `CGEventPost` échoue silencieusement : les métriques
renvoient alors ``send_ok=False``.
"""

from __future__ import annotations

import os
import time
from typing import Any

import AppKit
import objc
import Quartz

from phenix_voice.os_control.plateforme.base import SystemBackend

# Codes de touches virtuelles macOS (Carbon, HIToolbox/Events.h).
KVK_ANSI_A = 0x00
KVK_RETURN = 0x24
KVK_DELETE = 0x33
KVK_LEFT_ARROW = 0x7B

# Drapeaux portés par les vraies flèches du clavier ; certaines applications les attendent.
_ARROW_FLAGS = Quartz.kCGEventFlagMaskNumericPad | Quartz.kCGEventFlagMaskSecondaryFn
# Sans pause, certaines applications (Electron, navigateurs) perdent des caractères.
_KEY_DELAY_SECONDS = 0.001


def _post_key(code: int, flags: int = 0, text: str | None = None) -> int:
    """Poste appui + relâchement de la touche `code` ; renvoie le nombre d'événements créés."""
    posted = 0
    for pressed in (True, False):
        ev = Quartz.CGEventCreateKeyboardEvent(None, code, pressed)
        if ev is None:
            break
        # Drapeaux explicites : n'hérite pas d'un modificateur tenu (ex. Fn pour F8).
        Quartz.CGEventSetFlags(ev, flags)
        if text is not None:
            utf16_units = len(text.encode("utf-16-le")) // 2
            Quartz.CGEventKeyboardSetUnicodeString(ev, utf16_units, text)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev)
        posted += 1
    time.sleep(_KEY_DELAY_SECONDS)
    return posted


def _foreground_window_pid() -> int:
    """PID propriétaire de la fenêtre normale la plus en avant (interroge le WindowServer en direct)."""
    options = Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements
    windows = Quartz.CGWindowListCopyWindowInfo(options, Quartz.kCGNullWindowID) or []
    for info in windows:
        if int(info.get(Quartz.kCGWindowLayer, -1)) == 0:
            return int(info.get(Quartz.kCGWindowOwnerPID, 0) or 0)
    return 0


class BackendMacOS(SystemBackend):
    """Injection CGEvent Unicode et focus par PID d'application."""

    name = "macos"

    def _send_stats(self, requested: int, created: int) -> dict:
        """Métriques au format du backend Windows (+ application cible)."""
        authorized = bool(Quartz.CGPreflightPostEventAccess())
        inserted = created if authorized else 0
        stats: dict = {
            "events_requested": requested,
            "events_inserted": inserted,
            "send_ok": inserted == requested,
            "batch_count": 1 if requested else 0,
            "batch_results": [[requested, inserted]] if requested else [],
            "send_path": "cgevent",
            "target_class": self.foreground_info()[1],
        }
        if not authorized:
            stats["send_error"] = "accessibilite_refusee"
        return stats

    def send_text(self, text: str) -> dict:
        """Un événement Unicode par caractère ; `\\n` devient la touche Retour."""
        requested = created = 0
        for ch in text:
            if ch == "\r":
                continue
            requested += 2
            if ch == "\n":
                created += _post_key(KVK_RETURN)
            else:
                created += _post_key(KVK_ANSI_A, text=ch)
        return self._send_stats(requested, created)

    def send_backspaces(self, count: int) -> dict:
        """`count` pressions sur la touche Effacement (retour arrière)."""
        created = sum(_post_key(KVK_DELETE) for _ in range(count))
        return self._send_stats(2 * count, created)

    def select_left(self, movements: int, length: int) -> dict:
        """Flèche gauche × `movements`, puis Maj + Flèche gauche × `length`."""
        created = sum(_post_key(KVK_LEFT_ARROW, _ARROW_FLAGS) for _ in range(movements))
        shift_flags = _ARROW_FLAGS | Quartz.kCGEventFlagMaskShift
        created += sum(_post_key(KVK_LEFT_ARROW, shift_flags) for _ in range(length))
        return self._send_stats(2 * (movements + length), created)

    def foreground_target(self, exclude: int = 0) -> int:
        """PID de l'application active, 0 si c'est Phénix Voice lui-même."""
        app = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
        pid = int(app.processIdentifier()) if app is not None else 0
        return pid if pid and pid != os.getpid() else 0

    def activate_target(self, target: int) -> bool:
        """Réactive l'application `target` et attend que le WindowServer la place devant (≤ 300 ms)."""
        app = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(target)
        if app is None:
            return False
        nsapp = AppKit.NSApplication.sharedApplication()
        # macOS 14+ : activation coopérative, l'application active doit céder la main.
        if hasattr(nsapp, "yieldActivationToApplication_"):
            nsapp.yieldActivationToApplication_(app)
        app.activateWithOptions_(AppKit.NSApplicationActivateIgnoringOtherApps)
        for _ in range(10):
            if _foreground_window_pid() == target:
                # Laisse la fenêtre clé reprendre le focus clavier avant l'injection.
                time.sleep(0.05)
                return True
            time.sleep(0.03)
        return False

    def foreground_info(self) -> tuple[int, str]:
        """PID + nom de l'application active (le titre de fenêtre exigerait l'Enregistrement d'écran)."""
        app = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
        if app is None:
            return 0, ""
        return int(app.processIdentifier()), str(app.localizedName() or "")

    def prepare_floating_window(self, widget: Any) -> None:
        """Panneau non activable, visible sur tous les bureaux et même quand Phénix n'est pas actif.

        Le niveau « au premier plan » est déjà posé par Qt (`WindowStaysOnTopHint`).
        """
        view = objc.objc_object(c_void_p=int(widget.winId()))
        window = view.window()
        if window is None:
            return
        if window.isKindOfClass_(AppKit.NSPanel):
            window.setStyleMask_(window.styleMask() | AppKit.NSWindowStyleMaskNonactivatingPanel)
            window.setBecomesKeyOnlyIfNeeded_(True)
        window.setHidesOnDeactivate_(False)
        window.setCollectionBehavior_(
            AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces
            | AppKit.NSWindowCollectionBehaviorFullScreenAuxiliary
        )

    def missing_permissions(self) -> list[str]:
        """Vérifie Accessibilité et Surveillance de l'entrée ; ouvre la demande macOS si besoin."""
        missing: list[str] = []
        if not Quartz.CGPreflightPostEventAccess():
            Quartz.CGRequestPostEventAccess()
            missing.append("Accessibilité (écrire dans les autres applications)")
        if not Quartz.CGPreflightListenEventAccess():
            Quartz.CGRequestListenEventAccess()
            missing.append("Surveillance de l'entrée (touches F8/F9 et clics)")
        return missing
