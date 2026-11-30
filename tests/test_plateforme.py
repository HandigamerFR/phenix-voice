"""Couche plate-forme (os_control.plateforme) et choix du fournisseur ONNX.

Aucun événement clavier réel n'est envoyé : le backend est remplacé par un
faux backend qui enregistre les appels.
"""

from __future__ import annotations

import sys

import pytest

from phenix_voice.os_control import plateforme
from phenix_voice.os_control.plateforme import BackendSysteme, backend_systeme
from phenix_voice.os_control.shadow_buffer import ShadowBuffer
from phenix_voice.stt.engine import choose_execution_providers


class FauxBackend(BackendSysteme):
    """Enregistre les appels au lieu d'envoyer des touches."""

    nom = "faux"

    def __init__(self) -> None:
        self.appels: list[tuple] = []

    def envoyer_texte(self, texte: str) -> dict:
        self.appels.append(("texte", texte))
        return {"send_ok": True, "send_path": self.nom}

    def envoyer_retours_arriere(self, nombre: int) -> dict:
        self.appels.append(("retours", nombre))
        return {"send_ok": True, "send_path": self.nom}

    def selectionner_vers_gauche(self, deplacements: int, longueur: int) -> dict:
        self.appels.append(("selection", deplacements, longueur))
        return {"send_ok": True, "send_path": self.nom}


@pytest.fixture
def faux_backend(monkeypatch) -> FauxBackend:
    faux = FauxBackend()
    monkeypatch.setattr(plateforme, "_backend", faux)
    return faux


def test_backend_correspond_a_la_plateforme() -> None:
    attendu = {"win32": "win32", "darwin": "macos"}.get(sys.platform, "inerte")
    assert backend_systeme().nom == attendu


def test_backend_inerte_n_envoie_rien() -> None:
    inerte = BackendSysteme()
    assert inerte.envoyer_texte("abc")["send_ok"] is False
    assert inerte.cible_premier_plan() == 0
    assert inerte.infos_premier_plan() == (0, "")
    assert inerte.autorisations_manquantes() == []


def test_injection_et_remplacement_passent_par_le_backend(faux_backend) -> None:
    buffer = ShadowBuffer()
    buffer.inject_and_record("Bonjour", raw_text="bonjour")
    buffer.replace_last("Salut")
    assert faux_backend.appels == [("texte", "Bonjour"), ("retours", 7), ("texte", "Salut")]


def test_selection_d_un_mot_recule_puis_selectionne(faux_backend) -> None:
    buffer = ShadowBuffer()
    buffer.inject_and_record("le chat dort", raw_text="le chat dort")
    assert buffer.select_word_in_last_segments("chat")
    # « chat » finit 5 caractères avant la fin (« dort » + espace), longueur 4.
    assert faux_backend.appels[-1] == ("selection", 5, 4)


def test_fournisseur_directml_prioritaire(monkeypatch) -> None:
    monkeypatch.delenv("PHENIX_ONNX_PROVIDER", raising=False)
    providers, actif, iobinding = choose_execution_providers(
        ["DmlExecutionProvider", "CPUExecutionProvider"]
    )
    assert actif == "DmlExecutionProvider"
    assert iobinding is True
    assert providers[-1] == "CPUExecutionProvider"


def test_coreml_seulement_sur_demande(monkeypatch) -> None:
    disponibles = ["CoreMLExecutionProvider", "CPUExecutionProvider"]
    monkeypatch.delenv("PHENIX_ONNX_PROVIDER", raising=False)
    assert choose_execution_providers(disponibles)[1] == "CPUExecutionProvider"
    monkeypatch.setenv("PHENIX_ONNX_PROVIDER", "coreml")
    providers, actif, iobinding = choose_execution_providers(disponibles)
    assert actif == "CoreMLExecutionProvider"
    assert iobinding is False
    assert providers[0][0] == "CoreMLExecutionProvider"


def test_cpu_force(monkeypatch) -> None:
    monkeypatch.setenv("PHENIX_ONNX_PROVIDER", "cpu")
    assert choose_execution_providers(["DmlExecutionProvider", "CPUExecutionProvider"]) == (
        ["CPUExecutionProvider"],
        "CPUExecutionProvider",
        False,
    )
