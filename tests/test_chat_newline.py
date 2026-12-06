# -*- coding: utf-8 -*-
"""Retour chariot sans envoyer le message dans les applications de chat."""

from phenix_voice.os_control import injector
from phenix_voice.os_control.shadow_buffer import ShadowBuffer


def test_classes_chat_reconnues():
    assert injector.is_chat_window_class("Chrome_WidgetWin_1") is True
    assert injector.is_chat_window_class("MozillaWindowClass") is True
    assert injector.is_chat_window_class("Scintilla") is False


def test_evenements_maj_entree():
    events = injector._make_shift_enter_events()
    assert len(events) == 4
    keys = [event.union.ki.wVk for event in events]
    assert keys == [injector.VK_SHIFT, injector.VK_RETURN, injector.VK_RETURN, injector.VK_SHIFT]


def test_saut_de_ligne_chat_utilise_maj_entree(monkeypatch, tmp_path):
    """Dans OpenCode, « nouveau paragraphe » ne doit pas envoyer le message."""
    captured = []

    monkeypatch.setattr(
        "phenix_voice.os_control.shadow_buffer.choose_send_path", lambda: "sendinput"
    )
    monkeypatch.setattr(
        "phenix_voice.os_control.shadow_buffer.get_window_class_name",
        lambda _hwnd: "Chrome_WidgetWin_1",
    )
    monkeypatch.setattr(
        "phenix_voice.os_control.shadow_buffer._injector_user32.GetForegroundWindow",
        lambda: 123,
    )
    monkeypatch.setattr(
        ShadowBuffer,
        "_send_events_batched",
        classmethod(
            lambda cls, events: (
                captured.extend(events),
                {"events_requested": len(events), "events_inserted": len(events), "send_ok": True},
            )[1]
        ),
    )
    # Le journal d'injection n'est pas utilisé ici : on teste uniquement SendInput.
    buffer = ShadowBuffer(action_logger=lambda *_a, **_k: None)
    count, stats = buffer._send_text("ligne un\nligne deux")
    keys = [event.union.ki.wVk for event in captured]
    assert injector.VK_SHIFT in keys
    assert keys.count(injector.VK_RETURN) == 2  # appui + relâchement
    assert stats["newline_mode"] == "shift+enter"
    assert count == len("ligne un\nligne deux")


def test_saut_de_ligne_editeur_reste_entree_simple(monkeypatch, tmp_path):
    monkeypatch.setattr(
        "phenix_voice.os_control.shadow_buffer.choose_send_path", lambda: "sendinput"
    )
    monkeypatch.setattr(
        "phenix_voice.os_control.shadow_buffer.get_window_class_name",
        lambda _hwnd: "Scintilla",
    )
    monkeypatch.setattr(
        "phenix_voice.os_control.shadow_buffer._injector_user32.GetForegroundWindow",
        lambda: 123,
    )
    captured = []
    monkeypatch.setattr(
        ShadowBuffer,
        "_send_events_batched",
        classmethod(
            lambda cls, events: (
                captured.extend(events),
                {"events_requested": len(events), "events_inserted": len(events), "send_ok": True},
            )[1]
        ),
    )
    buffer = ShadowBuffer(action_logger=lambda *_a, **_k: None)
    _count, stats = buffer._send_text("ligne un\nligne deux")
    assert all(event.union.ki.wVk != injector.VK_SHIFT for event in captured)
    assert stats["newline_mode"] == "enter"
