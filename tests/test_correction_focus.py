# -*- coding: utf-8 -*-
"""Issue #24 : la correction doit aller dans le document, pas dans la fenêtre HUD."""

from __future__ import annotations

from types import SimpleNamespace

from phenix_voice.os_control import win32_api
from phenix_voice.services.correction import CorrectionMixin


def make_ctrl():
    logs: list[tuple] = []
    ctrl = SimpleNamespace(
        _correction_target_hwnd=123456,
        injection_logger=SimpleNamespace(
            log_action=lambda action, **kw: logs.append((action, kw))
        ),
        calls=logs,
    )
    return ctrl


def test_restauration_reussie_sans_alerte(monkeypatch):
    monkeypatch.setattr("phenix_voice.services.correction.focus_window", lambda _h: True)
    ctrl = make_ctrl()
    CorrectionMixin._restore_correction_target_focus(ctrl)
    assert ctrl.calls == []


def test_restauration_ratee_est_journalisee(monkeypatch):
    monkeypatch.setattr("phenix_voice.services.correction.focus_window", lambda _h: False)
    ctrl = make_ctrl()
    CorrectionMixin._restore_correction_target_focus(ctrl)
    assert ctrl.calls[0][0] == "focus_restore_failed"
    assert ctrl.calls[0][1]["hwnd"] == 123456


def test_focus_window_ne_reduit_pas_la_fenetre_cible(monkeypatch):
    from phenix_voice.os_control import win32_api

    calls: list[str] = []
    state = {"fg": 1}

    def show_window(*_a):
        calls.append("show")
        return True

    fake_user32 = SimpleNamespace(
        GetForegroundWindow=lambda: state["fg"],
        GetWindowThreadProcessId=lambda *_a: 99,
        AttachThreadInput=lambda *_a: True,
        SetForegroundWindow=lambda *_a: (
            calls.append("foreground") or state.update(fg=12345) or True
        ),
        ShowWindow=show_window,
    )
    monkeypatch.setattr(win32_api, "user32", fake_user32)
    monkeypatch.setattr(
        win32_api.kernel32, "GetCurrentThreadId", lambda: 42
    )
    assert win32_api.focus_window(12345) is True
    assert "show" not in calls
    assert "foreground" in calls


def test_protypes_win32_pour_les_handles_64_bits():
    """Sans argtypes, un HWND 64 bits est tronqué et SetForegroundWindow échoue."""
    assert win32_api.user32.SetForegroundWindow.argtypes
    assert win32_api.user32.GetForegroundWindow.restype
