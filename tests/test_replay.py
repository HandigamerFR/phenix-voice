# -*- coding: utf-8 -*-
"""Exigence 3 : « Écouter le segment » rejoue l'audio et coupe le micro pendant la lecture."""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np

from phenix_voice.main import PhenixVoiceController


def make_ctrl(audio, muted=False, sleeping=False):
    calls: list[tuple] = []
    ctrl = SimpleNamespace(
        shadow_buffer=SimpleNamespace(
            last_segment=SimpleNamespace(audio_pcm=audio) if audio is not None else None
        ),
        capture=SimpleNamespace(set_paused=lambda p: calls.append(("paused", p))),
        hud=SimpleNamespace(set_transcript=lambda *a: calls.append(("transcript", a))),
        injection_logger=SimpleNamespace(
            log_action=lambda action, **kw: calls.append((action, kw))
        ),
        is_muted=muted,
        is_sleeping=sleeping,
        calls=calls,
    )
    ctrl._resume_after_replay = lambda: PhenixVoiceController._resume_after_replay(ctrl)
    return ctrl


def test_replay_coupe_le_micro_et_joue_laudio(monkeypatch):
    played: list[tuple] = []
    monkeypatch.setattr(
        "phenix_voice.services.correction.sd.play",
        lambda data, samplerate: played.append((samplerate, len(data))),
    )
    monkeypatch.setattr(
        "phenix_voice.services.correction.QTimer.singleShot",
        lambda ms, cb: None,
    )
    ctrl = make_ctrl(np.zeros(16000, dtype=np.float32))
    PhenixVoiceController.replay_last_segment(ctrl)
    assert played == [(16000, 16000)]
    assert ("paused", True) in ctrl.calls
    assert any(action == "replay_started" for action, _ in ctrl.calls)


def test_replay_sans_audio_est_journalise(monkeypatch):
    ctrl = make_ctrl(None)
    PhenixVoiceController.replay_last_segment(ctrl)
    assert ("paused", True) not in ctrl.calls
    assert any(action == "replay_unavailable" for action, _ in ctrl.calls)


def test_reprise_respecte_muet_et_veille():
    ctrl = make_ctrl(None, muted=True)
    PhenixVoiceController._resume_after_replay(ctrl)
    assert ("paused", False) not in ctrl.calls
    assert any(action == "replay_finished" for action, _ in ctrl.calls)

    ctrl = make_ctrl(None, sleeping=True)
    PhenixVoiceController._resume_after_replay(ctrl)
    assert ("paused", False) not in ctrl.calls


def test_reprise_reactive_la_capture():
    ctrl = make_ctrl(None)
    PhenixVoiceController._resume_after_replay(ctrl)
    assert ("paused", False) in ctrl.calls
