"""Fixtures partagées pour éviter d'instancier plusieurs moteurs GPU en VRAM pendant les tests."""

from __future__ import annotations

import os

import pytest
from phenix_voice.stt.engine import WhisperDirectMLEngine


@pytest.fixture(scope="session")
def shared_engine() -> WhisperDirectMLEngine:
    """Moteur GPU partagé, sauté en CI (`PHENIX_SKIP_HARDWARE=1`).

    Sans ce garde-fou, trois tests DirectML initialize une session ONNX sur une
    machine sans GPU AMD et font échouer la chaîne de qualité (05/12).
    """
    if os.environ.get("PHENIX_SKIP_HARDWARE", "") == "1":
        pytest.skip("GPU/DirectML absent (PHENIX_SKIP_HARDWARE=1)")
    return WhisperDirectMLEngine()
