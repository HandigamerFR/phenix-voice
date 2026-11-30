"""Couche plate-forme (os_control.plateforme) et choix du fournisseur ONNX.

Aucun événement clavier réel n'est envoyé : le backend est remplacé par un
faux backend qui enregistre les appels.
"""

from __future__ import annotations

import sys

import pytest

from phenix_voice.os_control import plateforme
from phenix_voice.os_control.plateforme import SystemBackend, system_backend
from phenix_voice.os_control.shadow_buffer import ShadowBuffer
from phenix_voice.stt.engine import choose_execution_providers


class FakeBackend(SystemBackend):
    """Enregistre les appels au lieu d'envoyer des touches."""

    name = "faux"

    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def send_text(self, text: str) -> dict:
        self.calls.append(("texte", text))
        return {"send_ok": True, "send_path": self.name}

    def send_backspaces(self, count: int) -> dict:
        self.calls.append(("retours", count))
        return {"send_ok": True, "send_path": self.name}

    def select_left(self, movements: int, length: int) -> dict:
        self.calls.append(("selection", movements, length))
        return {"send_ok": True, "send_path": self.name}


@pytest.fixture
def fake_backend(monkeypatch) -> FakeBackend:
    fake = FakeBackend()
    monkeypatch.setattr(plateforme, "_backend", fake)
    return fake


def test_backend_matches_platform() -> None:
    expected = {"win32": "win32", "darwin": "macos"}.get(sys.platform, "inerte")
    assert system_backend().name == expected


def test_inactive_backend_does_not_send() -> None:
    inactive = SystemBackend()
    assert inactive.send_text("abc")["send_ok"] is False
    assert inactive.foreground_target() == 0
    assert inactive.foreground_info() == (0, "")
    assert inactive.missing_permissions() == []


def test_injection_and_replacement_use_backend(fake_backend) -> None:
    buffer = ShadowBuffer()
    buffer.inject_and_record("Bonjour", raw_text="bonjour")
    buffer.replace_last("Salut")
    assert fake_backend.calls == [("texte", "Bonjour"), ("retours", 7), ("texte", "Salut")]


def test_word_selection_moves_then_selects(fake_backend) -> None:
    buffer = ShadowBuffer()
    buffer.inject_and_record("le chat dort", raw_text="le chat dort")
    assert buffer.select_word_in_last_segments("chat")
    # « chat » finit 5 caractères avant la fin (« dort » + espace), longueur 4.
    assert fake_backend.calls[-1] == ("selection", 5, 4)


def test_directml_provider_preferred(monkeypatch) -> None:
    monkeypatch.delenv("PHENIX_ONNX_PROVIDER", raising=False)
    providers, active, iobinding = choose_execution_providers(
        ["DmlExecutionProvider", "CPUExecutionProvider"]
    )
    assert active == "DmlExecutionProvider"
    assert iobinding is True
    assert providers[-1] == "CPUExecutionProvider"


def test_coreml_only_when_requested(monkeypatch) -> None:
    available = ["CoreMLExecutionProvider", "CPUExecutionProvider"]
    monkeypatch.delenv("PHENIX_ONNX_PROVIDER", raising=False)
    assert choose_execution_providers(available)[1] == "CPUExecutionProvider"
    monkeypatch.setenv("PHENIX_ONNX_PROVIDER", "coreml")
    providers, active, iobinding = choose_execution_providers(available)
    assert active == "CoreMLExecutionProvider"
    assert iobinding is False
    assert providers[0][0] == "CoreMLExecutionProvider"


def test_forced_cpu(monkeypatch) -> None:
    monkeypatch.setenv("PHENIX_ONNX_PROVIDER", "cpu")
    assert choose_execution_providers(["DmlExecutionProvider", "CPUExecutionProvider"]) == (
        ["CPUExecutionProvider"],
        "CPUExecutionProvider",
        False,
    )
