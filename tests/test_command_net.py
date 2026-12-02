# -*- coding: utf-8 -*-
"""Commandes vitales : la voix fatiguée allonge « Couper Phénix » et le dit « Coupé »."""

from __future__ import annotations

import numpy as np

import phenix_voice.audio.fingerprints as fp
from phenix_voice.audio.fingerprints import AcousticCommandProtector


def test_command_accepted_up_to_2_5_seconds(monkeypatch):
    protector = AcousticCommandProtector()
    protector.templates = {"cmd": ("Couper Phénix", np.ones((3, 8), dtype=np.float32))}
    monkeypatch.setattr(
        fp, "_extract_compact_mel_embedding", lambda _audio: np.ones((3, 8), dtype=np.float32)
    )
    audio = np.zeros(int(2.2 * 16000), dtype=np.float32)
    assert protector.match_command(audio) == ("Couper Phénix", 0.0)


def test_command_rejected_beyond_2_5_seconds(monkeypatch):
    protector = AcousticCommandProtector()
    protector.templates = {"cmd": ("Couper Phénix", np.ones((3, 8), dtype=np.float32))}
    monkeypatch.setattr(
        fp, "_extract_compact_mel_embedding", lambda _audio: np.ones((3, 8), dtype=np.float32)
    )
    audio = np.zeros(int(2.6 * 16000), dtype=np.float32)
    assert protector.match_command(audio) is None


def test_seuils_distincts_commandes_et_otan():
    protector = AcousticCommandProtector()
    assert protector.distance_threshold == 0.11
    assert protector.command_distance_threshold == 0.135
