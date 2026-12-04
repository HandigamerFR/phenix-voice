# -*- coding: utf-8 -*-
"""Couverture minimale des modules sans matériel (issue #15).

Aucun micro, GPU ni appel Win32 réel : mocks `SimpleNamespace` et tableaux numpy.
"""

from __future__ import annotations

import threading
from types import SimpleNamespace

import numpy as np

from phenix_voice.audio.capture import MicrophoneCapture
from phenix_voice.os_control import injector
from phenix_voice.profile import snapshot as snapshot_module
from phenix_voice.profile.snapshot import ProfileSnapshotManager
from phenix_voice.stt.onnx_dynamic_encoder import _reshape_const_names


def test_capture_paused_reset_le_segmenteur_et_ignore_les_blocs():
    resets: list[bool] = []
    segmenter = SimpleNamespace(reset=lambda: resets.append(True))
    cap = MicrophoneCapture(lambda _seg: None, segmenter=segmenter)
    cap.set_paused(True)
    cap._running = True
    cap._audio_callback(np.zeros((512, 1), dtype=np.float32), 512, None, None)
    assert cap._chunk_queue.empty()
    assert resets == [True]


def test_capture_emet_un_segment_depuis_la_file():
    emitted: list[np.ndarray] = []
    segmenter = SimpleNamespace(
        reset=lambda: None, feed_chunk=lambda chunk: chunk if chunk.sum() else None
    )
    cap = MicrophoneCapture(emitted.append, segmenter=segmenter)
    cap._running = True
    cap._chunk_queue.put(np.ones(512, dtype=np.float32))
    thread = threading.Thread(target=cap._worker_loop, daemon=True)
    thread.start()
    cap._chunk_queue.put(None)
    thread.join(timeout=2)
    assert len(emitted) == 1


def test_injector_genere_les_evenements_sans_injecter(monkeypatch):
    sent: list[int] = []
    fake_user32 = SimpleNamespace(
        SendInput=lambda count, events, size: sent.append(count) or count
    )
    monkeypatch.setattr(injector, "user32", fake_user32)
    assert len(injector._make_vk_events(injector.VK_BACK)) == 2
    assert len(injector._make_unicode_events(0x00E9)) == 2
    assert injector._send_inputs(injector._make_vk_events(injector.VK_BACK)) == 2
    assert sent == [2]


def test_snapshot_creation_et_restauration(monkeypatch, tmp_path):
    monkeypatch.setattr(snapshot_module, "PROFILE_DIRS", ("profil",), raising=False)
    monkeypatch.setattr(
        snapshot_module, "PROFILE_FILES", ("regles.json",), raising=False
    )
    monkeypatch.chdir(tmp_path)
    (tmp_path / "profil").mkdir()
    (tmp_path / "profil" / "voix.txt").write_text("d'avant", encoding="utf-8")
    (tmp_path / "regles.json").write_text("{}", encoding="utf-8")

    manager = ProfileSnapshotManager(snapshots_dir=tmp_path / "snapshots")
    info = manager.create_snapshot("avant_test")
    assert info is not None
    (tmp_path / "profil" / "voix.txt").write_text("apres", encoding="utf-8")

    assert manager.restore_snapshot(info.name) is True
    assert (tmp_path / "profil" / "voix.txt").read_text(encoding="utf-8") == "d'avant"
    assert manager.list_snapshots()


def test_detecte_les_reshape_dans_un_graphe_fictif():
    model = SimpleNamespace(
        graph=SimpleNamespace(
            node=[
                SimpleNamespace(op_type="Reshape", input=["x", "shape_1"]),
                SimpleNamespace(op_type="Add", input=["a", "b"]),
            ]
        )
    )
    assert _reshape_const_names(model) == {"shape_1"}
