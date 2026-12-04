"""Handle Win32 partagé (issu de main.py lors du découpage issue #18).

Les prototypes ctypes sont **obligatoires** sur Windows 64 bits : sans `argtypes`,
un HWND est passé comme `int` 32 bits et tronqué — `SetForegroundWindow` échoue
silencieusement, ce qui faisait injecter une correction dans la fenêtre HUD au
lieu du document cible (retour terrain 02/12).
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

user32.GetForegroundWindow.restype = wintypes.HWND
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.SetForegroundWindow.restype = wintypes.BOOL
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
user32.AttachThreadInput.restype = wintypes.BOOL
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]


def _handle_value(handle: object) -> int:
    """Valeur numérique d'un HWND (ctypes compare les pointeurs par identité)."""
    return int(getattr(handle, "value", handle) or 0)


def focus_window(hwnd: int) -> bool:
    """Redonne le focus à `hwnd` et vérifie que Windows l'a réellement accordé.

    `AttachThreadInput` contourne la restriction Windows qui interdit à un
    processus d'arracher le focus à un autre sans action utilisateur — cas
    exact d'une correction validée à la voix pendant que le document est ailleurs.
    """
    if not hwnd:
        return False
    target = wintypes.HWND(hwnd)
    target_value = _handle_value(target)
    foreground = user32.GetForegroundWindow()
    if _handle_value(foreground) == target_value:
        return True
    foreground_thread = user32.GetWindowThreadProcessId(foreground, None)
    current_thread = kernel32.GetCurrentThreadId()
    attached = False
    if foreground_thread and foreground_thread != current_thread:
        attached = bool(user32.AttachThreadInput(current_thread, foreground_thread, True))
    # On ne touche PAS à ShowWindow/BringWindowToTop : ils peuvent réduire ou
    # réordonner la fenêtre cible (retour terrain 04/12 21:56).
    try:
        user32.SetForegroundWindow(target)
    finally:
        if attached:
            user32.AttachThreadInput(current_thread, foreground_thread, False)
    return _handle_value(user32.GetForegroundWindow()) == target_value
