# -*- coding: utf-8 -*-
"""Issue #25 : lecture du texte cible, sans OCR, sans réseau, sans modification."""

from __future__ import annotations

import sys
from types import SimpleNamespace

from phenix_voice.os_control.target_reader import (
    NoOpTargetReader,
    TargetText,
    UIAReader,
    build_target_reader,
)


def test_noop_reader_retourne_toujours_rien():
    assert NoOpTargetReader().read() is None


def test_desactivation_par_variable_ou_argument(monkeypatch):
    assert isinstance(build_target_reader(enabled=False), NoOpTargetReader)
    monkeypatch.setenv("PHENIX_UIA", "0")
    assert isinstance(build_target_reader(), NoOpTargetReader)


def test_uia_reader_lit_la_valeur_du_controle_focalise(monkeypatch):
    control = SimpleNamespace(
        GetValuePattern=lambda: SimpleNamespace(Value="Bonjour le monde"),
        GetTextPattern=lambda: SimpleNamespace(
            DocumentRange=SimpleNamespace(GetText=lambda _n: "Bonjour le monde"),
            GetSelection=lambda: [],
        ),
        Name="Dicté de test.txt - Notepad++",
    )
    monkeypatch.setitem(
        sys.modules, "uiautomation", SimpleNamespace(GetFocusedControl=lambda: control)
    )
    result = UIAReader().read()
    assert result == TargetText(
        text="Bonjour le monde", caret=-1, window="Dicté de test.txt - Notepad++"
    )


def test_uia_reader_sans_controle_retourne_rien(monkeypatch):
    monkeypatch.setitem(
        sys.modules, "uiautomation", SimpleNamespace(GetFocusedControl=lambda: None)
    )
    assert UIAReader().read() is None


def test_dependance_absente_donne_le_lecteur_inerte(monkeypatch):
    monkeypatch.setitem(sys.modules, "uiautomation", None)
    assert isinstance(build_target_reader(), NoOpTargetReader)
