# -*- coding: utf-8 -*-
"""Routage des intentions (issue #18) : table intent -> handler et filtre épellation.

Avant le refactoring, `_stt_worker_loop` enchaînait 16 branches `if` et aucun
test ne parcourait ce routage. Ces tests appellent directement `dispatch_intent`
avec un contrôleur factice : aucun GPU, microphone ou fichier requis.
"""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np

from phenix_voice.main import _INTENT_HANDLERS, acoustic_match_for_mode, dispatch_intent
from phenix_voice.services.mic_state import MicStateMixin
from phenix_voice.postprocess.punctuation import VoiceIntentType


def make_ctrl(**overrides):
    """Contrôleur factice : seuls les attributs utilisés par les handlers sont présents."""
    calls: list[tuple] = []

    def log(action, **details):
        calls.append((action, details))

    def record(name):
        def fn(*args, **kwargs):
            calls.append((name, {"args": args, "kwargs": kwargs}))

        return fn

    ctrl = SimpleNamespace(
        _spelling_mode=False,
        _correction_open=False,
        is_muted=False,
        is_sleeping=False,
        injection_logger=SimpleNamespace(
            log_action=log,
            clear_segment_context=record("clear_segment_context"),
        ),
        hud=SimpleNamespace(
            set_state=record("set_state"),
            set_transcript=record("set_transcript"),
        ),
        processor=SimpleNamespace(reset_context=record("reset_context")),
        _exit_spelling_mode=record("exit_spelling"),
        mute_mic_completely=record("mute"),
        apply_pending_correction=record("apply_pending"),
        _spelling_casing=SimpleNamespace(apply_command=record("apply_casing")),
        calls=calls,
    )
    ctrl.set_sleep_state = lambda sleeping, source="voice", **kw: MicStateMixin.set_sleep_state(
        ctrl, sleeping, source, **kw
    )
    for key, value in overrides.items():
        setattr(ctrl, key, value)
    return ctrl


def make_result(text="Bonjour"):
    """Résultat STT minimal (les handlers ne lisent que ces champs)."""
    return SimpleNamespace(text=text, alternatives=[], total_ms=12.0)


def make_processed(intent, **overrides):
    """Utterance traitée minimale."""
    base = dict(
        intent=intent,
        text_to_inject="",
        target_arg="",
        choice_index=0,
        symbol_choices=None,
        symbol_char="",
        symbol_form="",
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def test_table_couvre_toutes_les_intentions():
    """Aucune intention ne doit rester sans handler (ni handler orphelin)."""
    assert set(_INTENT_HANDLERS) == set(VoiceIntentType)
    assert len(_INTENT_HANDLERS) == len(VoiceIntentType)


def test_dispatch_mute():
    ctrl = make_ctrl()
    assert (
        dispatch_intent(ctrl, make_processed(VoiceIntentType.MUTE_MIC), make_result(), None, None)
        is True
    )
    assert [name for name, _ in ctrl.calls] == ["mute", "command_executed", "clear_segment_context"]


def test_dispatch_sleep_puis_wake():
    ctrl = make_ctrl()
    dispatch_intent(ctrl, make_processed(VoiceIntentType.SLEEP), make_result(), None, None)
    assert ctrl.is_sleeping is True
    assert [name for name, _ in ctrl.calls] == [
        "exit_spelling",
        "set_state",
        "sleep_state_changed",
        "command_executed",
        "clear_segment_context",
    ]

    ctrl.calls.clear()
    dispatch_intent(ctrl, make_processed(VoiceIntentType.WAKE), make_result(), None, None)
    assert ctrl.is_sleeping is False
    assert "reset_context" in [name for name, _ in ctrl.calls]
    assert (
        "set_transcript",
        {"args": ("Écoute reprise — Parlez librement", 12.0), "kwargs": {}},
    ) in ctrl.calls


def test_spelling_mode_ignore_une_commande_non_autorisee():
    """En épellation, « Ouvrir le studio » est journalisé puis ignoré sans effet de bord."""
    ctrl = make_ctrl(_spelling_mode=True)
    assert (
        dispatch_intent(
            ctrl, make_processed(VoiceIntentType.OPEN_STUDIO), make_result(), None, None
        )
        is False
    )
    assert [name for name, _ in ctrl.calls] == ["spelling_command_ignored", "clear_segment_context"]


def test_spelling_mode_allow_apply_correction_seulement_si_correction_ouverte():
    ctrl = make_ctrl(_spelling_mode=True, _correction_open=False)
    assert (
        dispatch_intent(
            ctrl, make_processed(VoiceIntentType.APPLY_CORRECTION), make_result(), None, None
        )
        is False
    )

    ctrl = make_ctrl(_spelling_mode=True, _correction_open=True)
    assert (
        dispatch_intent(
            ctrl, make_processed(VoiceIntentType.APPLY_CORRECTION), make_result(), None, None
        )
        is True
    )
    assert "apply_pending" in [name for name, _ in ctrl.calls]


def test_spelling_casing_command_consomme_le_souffle_sans_injection():
    """« Majuscule » en épellation change l'état et ne tente aucune injection."""
    ctrl = make_ctrl(_spelling_mode=True)
    result = make_result("Majuscule")
    assert (
        dispatch_intent(ctrl, make_processed(VoiceIntentType.DICTATION), result, None, None) is True
    )
    names = [name for name, _ in ctrl.calls]
    assert "apply_casing" in names
    assert "clear_segment_context" in names
    assert "inject_text" not in names


def test_intention_inconnue_sans_effet():
    """Une intention non enregistrée est ignorée (comportement historique de la boucle)."""
    ctrl = make_ctrl()
    assert dispatch_intent(ctrl, make_processed("inconnu"), make_result(), None, None) is True
    assert ctrl.calls == []


def test_filet_de_commandes_desactive_en_epellation():
    """« Alpha » ne doit pas être arbitré en « Effacer ça » puis ignoré."""
    calls: list[np.ndarray] = []

    def match(segment):
        calls.append(segment)
        return ("Effacer ça", 0.05)

    protector = SimpleNamespace(match_command=match)
    segment = np.zeros(16000, dtype=np.float32)
    assert acoustic_match_for_mode(protector, segment, True) is None
    assert calls == []
    assert acoustic_match_for_mode(protector, segment, False) == ("Effacer ça", 0.05)
    assert calls == [segment]


def test_corriger_texte_route_vers_la_cible_uia():
    """« Corriger X » n'utilise plus seulement le ShadowBuffer."""
    ctrl = make_ctrl()
    calls: list[tuple] = []
    ctrl.correct_target = lambda target, occ: calls.append((target, occ))
    processed = make_processed(VoiceIntentType.OPEN_CORRECTION)
    processed.target_arg = "machin"
    processed.occurrence = 2
    dispatch_intent(ctrl, processed, make_result(), None, None)
    assert calls == [("machin", 2)]


def test_commande_parametree_dispatchee_selon_le_registre():
    ctrl = make_ctrl()
    calls: list[str] = []
    ctrl.correct_target = lambda t, o: calls.append("corriger")
    ctrl.select_target = lambda t, o: calls.append("sélectionner")
    ctrl.copy_selection = lambda: calls.append("copier")
    ctrl.restore_profile_snapshot = lambda t: calls.append("restaurer")
    for name in ("corriger", "sélectionner", "copier", "restaurer"):
        processed = make_processed(VoiceIntentType.COMMAND)
        processed.command_name = name
        processed.target_arg = "mot"
        dispatch_intent(ctrl, processed, make_result(), None, None)
    assert calls == ["corriger", "sélectionner", "copier", "restaurer"]
