# -*- coding: utf-8 -*-
"""Issue #20 : mode privé et purge des données de dictée."""

from __future__ import annotations

import time
import os

from phenix_voice.profile.log_policy import (
    private_mode,
    purge_old_files,
    should_log_action,
    should_log_segment,
)


def test_mode_prive_ne_garde_que_les_erreurs(monkeypatch):
    monkeypatch.setenv("PHENIX_PRIVATE", "1")
    assert private_mode() is True
    assert should_log_segment() is False
    assert should_log_action("inject_text") is False
    assert should_log_action("exception") is True


def test_mode_normal_tout_est_journalise(monkeypatch):
    monkeypatch.delenv("PHENIX_PRIVATE", raising=False)
    assert private_mode() is False
    assert should_log_segment() is True
    assert should_log_action("inject_text") is True


def test_purge_supprime_les_wav_anciens_en_premier(tmp_path):
    old = tmp_path / "old.wav"
    recent = tmp_path / "recent.wav"
    old.write_bytes(b"x" * 100)
    recent.write_bytes(b"x" * 100)
    now = time.time()
    os.utime(old, (now - 40 * 86400, now - 40 * 86400))
    os.utime(recent, (now, now))
    removed = purge_old_files([old, recent], max_days=30, max_mb=200, now=now)
    assert removed == [old]
    assert recent.exists()
