# -*- coding: utf-8 -*-
"""Issues #10/#11/#12 : journal asynchrone et ordre snapshot avant apprentissage."""

from __future__ import annotations

from types import SimpleNamespace

from phenix_voice.profile import snapshot as snapshot_module
from phenix_voice.profile.log_writer import AsyncWriter
from phenix_voice.profile.snapshot import InjectionTraceLogger, SessionTraceLogger
from phenix_voice.services.correction import CorrectionMixin


def test_async_writer_ecrit_les_lignes_dans_l_ordre(tmp_path):
    path = tmp_path / "journal.jsonl"
    writer = AsyncWriter()
    for i in range(5):
        writer.write_jsonl(path, {"i": i})
    writer.close()
    lines = [ln for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(lines) == 5
    assert '"i": 4' in lines[-1]


def test_session_trace_est_asynchrone(tmp_path):
    logger = SessionTraceLogger(audio_dir=tmp_path / "audio", log_path=tmp_path / "trace.jsonl")
    ts = logger.log(None, "bonjour", "bonjour", "dictation", " Bonjour")
    assert ts is not None
    logger.close()
    lines = logger.log_path.read_text(encoding="utf-8").splitlines()
    assert '"raw_stt": "bonjour"' in lines[0]


def test_injection_trace_est_asynchrone(monkeypatch, tmp_path):
    monkeypatch.setattr(snapshot_module, "_get_foreground_window_info", lambda: (0, ""))
    logger = InjectionTraceLogger(log_path=tmp_path / "inject.jsonl", session_id="test")
    logger.log_action("inject_text", text="bonjour")
    logger.close()
    assert '"action": "inject_text"' in logger.log_path.read_text(encoding="utf-8")


def test_fenetre_avant_mise_en_cache_et_etape_synchrone(monkeypatch, tmp_path):
    """06/12 : pas d'appel Win32 à chaque log, et étape lisible même sans close."""
    calls = []
    monkeypatch.setattr(
        snapshot_module,
        "_get_foreground_window_info",
        lambda: calls.append(1) or (123, "OpenCode"),
    )
    logger = InjectionTraceLogger(log_path=tmp_path / "inject.jsonl", session_id="test")
    for _ in range(20):
        logger.log_action("stt_stage", stage="arbitrated")
    assert len(calls) == 1
    logger.log_action_now("stt_stage", stage="dispatch")
    text = logger.log_path.read_text(encoding="utf-8")  # sans close()
    assert '"stage": "dispatch"' in text
    logger.close()


def test_snapshot_precede_l_apprentissage():
    order: list[str] = []
    ctrl = SimpleNamespace(
        snapshot_manager=SimpleNamespace(
            create_snapshot=lambda label: order.append(f"snapshot:{label}")
        ),
        _save_learned_correction_sample=lambda *a, **kw: order.append("save"),
    )
    CorrectionMixin._snapshot_then_save(ctrl, None, "entendu", "corrigé")
    assert order == ["snapshot:avant_correction", "save"]
