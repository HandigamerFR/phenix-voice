"""Backend Windows : injection SendInput / messages Win32, focus HWND et HUD `WS_EX_NOACTIVATE`.

Reprend à l'identique la logique historique de `shadow_buffer.py`, `main.py`
et `ui/hud.py` (voir `injector.py` pour le choix du chemin d'envoi).
"""

from __future__ import annotations

import ctypes
import time
from typing import Any

from phenix_voice.os_control.injector import (
    INPUT,
    VK_BACK,
    VK_RETURN,
    _make_unicode_events,
    _make_vk_events,
    _send_inputs,
    choose_send_path,
    get_window_class_name,
    send_backspaces_via_messages,
    send_text_via_messages,
    user32,
)
from phenix_voice.os_control.plateforme.base import BackendSysteme

VK_LEFT = 0x25
VK_SHIFT = 0x10

GWL_EXSTYLE = -20
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080


def _envoyer_par_lots(events: list[INPUT], batch_size: int = 64) -> dict:
    """Envoie les événements `SendInput` par lots de 64 pour éviter toute saturation de la file Win32."""
    requested = len(events)
    inserted_total = 0
    batches: list[list[int]] = []
    for idx in range(0, len(events), batch_size):
        batch = events[idx : idx + batch_size]
        inserted = _send_inputs(batch)
        inserted_total += inserted
        batches.append([len(batch), inserted])
    return {
        "events_requested": requested,
        "events_inserted": inserted_total,
        "send_ok": inserted_total == requested,
        "batch_count": len(batches),
        "batch_results": batches,
    }


class BackendWin32(BackendSysteme):
    """Injection Win32 (SendInput, repli messages pour le Bloc-notes Win11) et focus HWND."""

    nom = "win32"

    def envoyer_texte(self, texte: str) -> dict:
        """Injecte `texte` via le chemin adapté à la fenêtre cible (`messages` pour Notepad Win11, sinon `SendInput`)."""
        path = choose_send_path()
        target_hwnd = int(user32.GetForegroundWindow() or 0)
        target_class = get_window_class_name(target_hwnd)

        if path == "messages":
            result = send_text_via_messages(texte, target_hwnd)
            if result.get("ok"):
                msgs = int(result.get("message_count", 0))
                return {
                    "events_requested": msgs,
                    "events_inserted": msgs,
                    "send_ok": True,
                    "batch_count": 1,
                    "batch_results": [[msgs, msgs]],
                    "send_path": "messages",
                    "target_class": target_class,
                    "focus_hwnd": result.get("focus_hwnd"),
                }
            # repli SendInput (fenêtre focalisée indisponible, etc.)
            fallback_reason = result.get("reason")
        else:
            fallback_reason = None

        events: list[INPUT] = []
        for ch in texte:
            if ch == "\r":
                continue
            if ch == "\n":
                events.extend(_make_vk_events(VK_RETURN))
            else:
                raw = ch.encode("utf-16-le")
                for i in range(0, len(raw), 2):
                    code_unit = int.from_bytes(raw[i : i + 2], byteorder="little")
                    events.extend(_make_unicode_events(code_unit))

        send_stats = _envoyer_par_lots(events)
        send_stats["target_class"] = target_class
        if path == "messages":
            send_stats["send_path"] = "sendinput_fallback"
            send_stats["messages_fallback_reason"] = fallback_reason
        else:
            send_stats["send_path"] = "sendinput"
        return send_stats

    def envoyer_retours_arriere(self, nombre: int) -> dict:
        """Envoie `nombre` retours arrière (`VK_BACK`) par le même chemin que `envoyer_texte`."""
        path = choose_send_path()
        target_hwnd = int(user32.GetForegroundWindow() or 0)
        target_class = get_window_class_name(target_hwnd)

        if path == "messages":
            result = send_backspaces_via_messages(nombre, target_hwnd)
            if result.get("ok"):
                msgs = int(result.get("message_count", 0))
                return {
                    "events_requested": msgs,
                    "events_inserted": msgs,
                    "send_ok": True,
                    "batch_count": 1,
                    "batch_results": [[msgs, msgs]],
                    "send_path": "messages",
                    "target_class": target_class,
                    "focus_hwnd": result.get("focus_hwnd"),
                }
            fallback_reason = result.get("reason")
        else:
            fallback_reason = None

        events: list[INPUT] = []
        for _ in range(nombre):
            events.extend(_make_vk_events(VK_BACK))
        send_stats = _envoyer_par_lots(events)
        send_stats["target_class"] = target_class
        if path == "messages":
            send_stats["send_path"] = "sendinput_fallback"
            send_stats["messages_fallback_reason"] = fallback_reason
        else:
            send_stats["send_path"] = "sendinput"
        return send_stats

    def selectionner_vers_gauche(self, deplacements: int, longueur: int) -> dict:
        """`Left` × `deplacements` puis `Shift + Left` × `longueur` en SendInput."""
        events: list[INPUT] = []
        for _ in range(deplacements):
            events.extend(_make_vk_events(VK_LEFT))
        shift_down, shift_up = _make_vk_events(VK_SHIFT)
        events.append(shift_down)
        for _ in range(longueur):
            events.extend(_make_vk_events(VK_LEFT))
        events.append(shift_up)
        send_stats = _envoyer_par_lots(events)
        send_stats["send_path"] = "sendinput"
        return send_stats

    def cible_premier_plan(self, exclure: int = 0) -> int:
        """HWND au premier plan, sauf s'il s'agit du HUD (`exclure`)."""
        fg = int(user32.GetForegroundWindow() or 0)
        return fg if fg and fg != exclure else 0

    def activer_cible(self, cible: int) -> bool:
        """`SetForegroundWindow` (3 essais espacés de 40 ms)."""
        for _ in range(3):
            user32.SetForegroundWindow(cible)
            time.sleep(0.04)
            if int(user32.GetForegroundWindow() or 0) == cible:
                return True
        return False

    def infos_premier_plan(self) -> tuple[int, str]:
        """HWND + titre de la fenêtre au premier plan."""
        hwnd = int(user32.GetForegroundWindow() or 0)
        if not hwnd:
            return 0, ""
        buf = ctypes.create_unicode_buffer(512)
        user32.GetWindowTextW(hwnd, buf, 512)
        return hwnd, (buf.value or "").strip()

    def preparer_fenetre_flottante(self, widget: Any) -> None:
        """Force `WS_EX_NOACTIVATE | WS_EX_TOPMOST | WS_EX_TOOLWINDOW` sur le HWND du widget."""
        hwnd = int(widget.winId())
        if hwnd:
            ex_style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            user32.SetWindowLongW(
                hwnd,
                GWL_EXSTYLE,
                ex_style | WS_EX_NOACTIVATE | WS_EX_TOPMOST | WS_EX_TOOLWINDOW,
            )
