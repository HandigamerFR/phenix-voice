# -*- coding: utf-8 -*-
"""Watchdog anti-blocage de la transcription (retour terrain 06/12)."""

import time
from types import SimpleNamespace

from phenix_voice.main import PhenixVoiceController
from phenix_voice.ui.hud import MicState


def test_watchdog_rend_la_main_apres_un_souffle_bloque(monkeypatch):
    """Un souffle resté en transcription repasse en écoute et est journalisé."""
    logs = []
    states = []
    transcripts = []
    ctrl = SimpleNamespace(
        _running=True,
        _transcribing_since=time.monotonic() - 30.0,
        is_muted=False,
        is_sleeping=False,
        injection_logger=SimpleNamespace(log_action=lambda action, **kw: logs.append((action, kw))),
        hud=SimpleNamespace(
            set_state=lambda state: states.append(state),
            set_transcript=lambda *args: transcripts.append(args),
        ),
    )
    PhenixVoiceController._check_transcription_watchdog(ctrl)
    assert states == [MicState.LISTENING]
    assert logs[0][0] == "transcription_stalled"
    assert transcripts
    assert ctrl._transcribing_since == 0.0


def test_watchdog_ne_rien_faire_si_le_souffle_est_en_cours():
    """Une transcription légitime (~350 ms) ne doit pas être coupée."""
    ctrl = SimpleNamespace(
        _running=True,
        _transcribing_since=time.monotonic() - 1.0,
        injection_logger=SimpleNamespace(log_action=lambda *_a, **_k: None),
        hud=SimpleNamespace(set_state=lambda *_a: None, set_transcript=lambda *_a: None),
    )
    PhenixVoiceController._check_transcription_watchdog(ctrl)
    assert ctrl._transcribing_since > 0


def test_etapes_desactivees_par_variable(monkeypatch):
    """PHENIX_TRACE_STAGES=0 coupe la journalisation verbeuse."""
    monkeypatch.setenv("PHENIX_TRACE_STAGES", "0")
    logs = []
    ctrl = SimpleNamespace(
        injection_logger=SimpleNamespace(log_action=lambda action, **kw: logs.append((action, kw)))
    )
    PhenixVoiceController._stage(ctrl, "transcribed")
    assert logs == []
