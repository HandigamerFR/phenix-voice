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

from phenix_voice.os_control.plateforme.base import BackendSysteme

# Codes de touches virtuelles macOS (Carbon, HIToolbox/Events.h).
KVK_ANSI_A = 0x00
KVK_RETURN = 0x24
KVK_DELETE = 0x33
KVK_LEFT_ARROW = 0x7B

# Drapeaux portés par les vraies flèches du clavier ; certaines applications les attendent.
_DRAPEAUX_FLECHE = Quartz.kCGEventFlagMaskNumericPad | Quartz.kCGEventFlagMaskSecondaryFn
# Sans pause, certaines applications (Electron, navigateurs) perdent des caractères.
_PAUSE_ENTRE_TOUCHES_S = 0.001


def _poster_touche(code: int, drapeaux: int = 0, texte: str | None = None) -> int:
    """Poste appui + relâchement de la touche `code` ; renvoie le nombre d'événements créés."""
    postes = 0
    for appui in (True, False):
        ev = Quartz.CGEventCreateKeyboardEvent(None, code, appui)
        if ev is None:
            break
        # Drapeaux explicites : n'hérite pas d'un modificateur tenu (ex. Fn pour F8).
        Quartz.CGEventSetFlags(ev, drapeaux)
        if texte is not None:
            unites_utf16 = len(texte.encode("utf-16-le")) // 2
            Quartz.CGEventKeyboardSetUnicodeString(ev, unites_utf16, texte)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev)
        postes += 1
    time.sleep(_PAUSE_ENTRE_TOUCHES_S)
    return postes


def _pid_fenetre_premier_plan() -> int:
    """PID propriétaire de la fenêtre normale la plus en avant (interroge le WindowServer en direct)."""
    options = Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements
    fenetres = Quartz.CGWindowListCopyWindowInfo(options, Quartz.kCGNullWindowID) or []
    for info in fenetres:
        if int(info.get(Quartz.kCGWindowLayer, -1)) == 0:
            return int(info.get(Quartz.kCGWindowOwnerPID, 0) or 0)
    return 0


class BackendMacOS(BackendSysteme):
    """Injection CGEvent Unicode et focus par PID d'application."""

    nom = "macos"

    def _stats_envoi(self, demandes: int, crees: int) -> dict:
        """Métriques au format du backend Windows (+ application cible)."""
        autorise = bool(Quartz.CGPreflightPostEventAccess())
        inseres = crees if autorise else 0
        stats: dict = {
            "events_requested": demandes,
            "events_inserted": inseres,
            "send_ok": inseres == demandes,
            "batch_count": 1 if demandes else 0,
            "batch_results": [[demandes, inseres]] if demandes else [],
            "send_path": "cgevent",
            "target_class": self.infos_premier_plan()[1],
        }
        if not autorise:
            stats["send_error"] = "accessibilite_refusee"
        return stats

    def envoyer_texte(self, texte: str) -> dict:
        """Un événement Unicode par caractère ; `\\n` devient la touche Retour."""
        demandes = crees = 0
        for ch in texte:
            if ch == "\r":
                continue
            demandes += 2
            if ch == "\n":
                crees += _poster_touche(KVK_RETURN)
            else:
                crees += _poster_touche(KVK_ANSI_A, texte=ch)
        return self._stats_envoi(demandes, crees)

    def envoyer_retours_arriere(self, nombre: int) -> dict:
        """`nombre` pressions sur la touche Effacement (retour arrière)."""
        crees = sum(_poster_touche(KVK_DELETE) for _ in range(nombre))
        return self._stats_envoi(2 * nombre, crees)

    def selectionner_vers_gauche(self, deplacements: int, longueur: int) -> dict:
        """Flèche gauche × `deplacements`, puis Maj + Flèche gauche × `longueur`."""
        crees = sum(_poster_touche(KVK_LEFT_ARROW, _DRAPEAUX_FLECHE) for _ in range(deplacements))
        maj = _DRAPEAUX_FLECHE | Quartz.kCGEventFlagMaskShift
        crees += sum(_poster_touche(KVK_LEFT_ARROW, maj) for _ in range(longueur))
        return self._stats_envoi(2 * (deplacements + longueur), crees)

    def cible_premier_plan(self, exclure: int = 0) -> int:
        """PID de l'application active, 0 si c'est Phénix Voice lui-même."""
        app = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
        pid = int(app.processIdentifier()) if app is not None else 0
        return pid if pid and pid != os.getpid() else 0

    def activer_cible(self, cible: int) -> bool:
        """Réactive l'application `cible` et attend que le WindowServer la place devant (≤ 300 ms)."""
        app = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(cible)
        if app is None:
            return False
        nsapp = AppKit.NSApplication.sharedApplication()
        # macOS 14+ : activation coopérative, l'application active doit céder la main.
        if hasattr(nsapp, "yieldActivationToApplication_"):
            nsapp.yieldActivationToApplication_(app)
        app.activateWithOptions_(AppKit.NSApplicationActivateIgnoringOtherApps)
        for _ in range(10):
            if _pid_fenetre_premier_plan() == cible:
                # Laisse la fenêtre clé reprendre le focus clavier avant l'injection.
                time.sleep(0.05)
                return True
            time.sleep(0.03)
        return False

    def infos_premier_plan(self) -> tuple[int, str]:
        """PID + nom de l'application active (le titre de fenêtre exigerait l'Enregistrement d'écran)."""
        app = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
        if app is None:
            return 0, ""
        return int(app.processIdentifier()), str(app.localizedName() or "")

    def preparer_fenetre_flottante(self, widget: Any) -> None:
        """Panneau non activable, visible sur tous les bureaux et même quand Phénix n'est pas actif.

        Le niveau « au premier plan » est déjà posé par Qt (`WindowStaysOnTopHint`).
        """
        vue = objc.objc_object(c_void_p=int(widget.winId()))
        fenetre = vue.window()
        if fenetre is None:
            return
        if fenetre.isKindOfClass_(AppKit.NSPanel):
            fenetre.setStyleMask_(fenetre.styleMask() | AppKit.NSWindowStyleMaskNonactivatingPanel)
            fenetre.setBecomesKeyOnlyIfNeeded_(True)
        fenetre.setHidesOnDeactivate_(False)
        fenetre.setCollectionBehavior_(
            AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces
            | AppKit.NSWindowCollectionBehaviorFullScreenAuxiliary
        )

    def autorisations_manquantes(self) -> list[str]:
        """Vérifie Accessibilité et Surveillance de l'entrée ; ouvre la demande macOS si besoin."""
        manquantes: list[str] = []
        if not Quartz.CGPreflightPostEventAccess():
            Quartz.CGRequestPostEventAccess()
            manquantes.append("Accessibilité (écrire dans les autres applications)")
        if not Quartz.CGPreflightListenEventAccess():
            Quartz.CGRequestListenEventAccess()
            manquantes.append("Surveillance de l'entrée (touches F8/F9 et clics)")
        return manquantes
