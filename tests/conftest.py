"""Fixtures partagées pour éviter d'instancier plusieurs moteurs GPU en VRAM pendant les tests."""

from __future__ import annotations

import os

import pytest
from phenix_voice.stt.engine import WhisperDirectMLEngine


@pytest.fixture(scope="session")
def shared_engine() -> WhisperDirectMLEngine:
    if os.environ.get("PHENIX_SKIP_HARDWARE") == "1":
        pytest.skip("PHENIX_SKIP_HARDWARE=1 : moteur Whisper non chargé")
    return WhisperDirectMLEngine()


def pytest_sessionfinish(session, exitstatus) -> None:
    """Détruit les fenêtres Qt avant l'arrêt de l'interpréteur (abort aléatoire sous macOS sinon)."""
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        return
    for widget in QApplication.topLevelWidgets():
        widget.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()
