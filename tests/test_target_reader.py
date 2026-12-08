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
        text="Bonjour le monde",
        caret=len("Bonjour le monde"),
        window="Dicté de test.txt - Notepad++",
    )


def test_uia_descend_dans_un_controle_edit_fils(monkeypatch):
    """Notepad++/Chromium n'exposent pas ValuePattern sur la racine fenêtre."""
    child = SimpleNamespace(
        GetValuePattern=lambda: SimpleNamespace(Value="texte tapé à la main"),
        GetTextPattern=lambda: SimpleNamespace(
            DocumentRange=SimpleNamespace(GetText=lambda _n: "texte tapé à la main"),
            GetSelection=lambda: [],
        ),
        Name="edit",
        ClassName="Edit",
        ControlType=1,
    )
    root = SimpleNamespace(
        GetValuePattern=lambda: (_ for _ in ()).throw(AttributeError("pas de Value")),
        GetTextPattern=lambda: (_ for _ in ()).throw(AttributeError("pas de Text")),
        GetLegacyIAccessiblePattern=lambda: (_ for _ in ()).throw(AttributeError("pas de MSAA")),
        GetChildren=lambda: [child],
        Name="Notepad++",
        ClassName="Scintilla",
    )
    fake = SimpleNamespace(
        GetFocusedControl=lambda: root,
        ControlType=SimpleNamespace(EditControl=1, DocumentControl=2),
        FindControl=lambda _root, compare, maxDepth: child if compare(child, 1) else None,
    )
    monkeypatch.setitem(sys.modules, "uiautomation", fake)
    reader = UIAReader()
    result = reader.read(deep=True)
    assert result is not None
    assert result.text == "texte tapé à la main"
    assert reader.last_diagnostic.startswith("descendant-avec-texte")


def test_lecture_par_souffle_ne_parcours_pas_l_arbre_uia(monkeypatch):
    """06/12 : l'exploration Chromium figeait la transcription dès la première parole."""
    root = SimpleNamespace(
        GetValuePattern=lambda: SimpleNamespace(Value=""),
        GetTextPattern=lambda: SimpleNamespace(
            DocumentRange=SimpleNamespace(GetText=lambda _n: ""), GetSelection=lambda: []
        ),
        GetLegacyIAccessiblePattern=lambda: (_ for _ in ()).throw(
            AssertionError("MSAA ne doit pas etre appele pendant la dictée")
        ),
        GetChildren=lambda: (_ for _ in ()).throw(
            AssertionError("GetChildren ne doit pas etre appele pendant la dictée")
        ),
        Name="OpenCode",
        ClassName="Chrome_WidgetWin_1",
        ControlType=1,
    )
    fake = SimpleNamespace(
        GetFocusedControl=lambda: root,
        FindControl=lambda *_a, **_k: (_ for _ in ()).throw(
            AssertionError("FindControl ne doit pas etre appele pendant la dictée")
        ),
        ControlType=SimpleNamespace(EditControl=1, DocumentControl=2),
    )
    monkeypatch.setitem(sys.modules, "uiautomation", fake)
    reader = UIAReader()
    assert reader.read() is None
    assert reader.last_diagnostic == "racine-sans-texte"


def test_appel_uia_borne_rend_la_main_et_le_diagnostic():
    """06/12 : un appel COM bloqué ne doit jamais figer la fenêtre de correction."""
    import time

    reader = UIAReader()
    result = reader._bounded(lambda: time.sleep(0.3) or "texte", 0.05, "repli")
    assert result == "repli"
    assert reader.last_diagnostic == "uia-timeout"


def test_coupe_circuit_apres_un_timeout():
    """Après un blocage UIA, on ne crée plus de thread COM qui ne revient pas."""
    import time

    reader = UIAReader()
    assert reader._bounded(lambda: time.sleep(0.3), 0.05, "repli") == "repli"
    assert reader.disabled is True
    assert reader.read() is None
    assert reader.last_diagnostic == "uia-desactive-apres-timeout"


def test_uia_reader_sans_controle_retourne_rien(monkeypatch):
    monkeypatch.setitem(
        sys.modules, "uiautomation", SimpleNamespace(GetFocusedControl=lambda: None)
    )
    assert UIAReader().read() is None


def test_dependance_absente_donne_le_lecteur_inerte(monkeypatch):
    monkeypatch.setitem(sys.modules, "uiautomation", None)
    assert isinstance(build_target_reader(), NoOpTargetReader)


class FakeRange:
    def __init__(self, full: str, start: int, length: int):
        self.full = full
        self.start = start
        self.length = length
        self.cursor = start
        self.selected = False

    def GetText(self, _max: int = -1) -> str:
        return self.full[self.start : self.start + self.length]

    def FindText(self, text: str, _backward: bool, _ignore_case: bool):
        idx = self.full.casefold().find(text.casefold(), self.cursor)
        if idx < 0:
            return None
        self.cursor = idx + len(text)
        return FakeRange(self.full, idx, len(text))

    def Select(self) -> bool:
        self.selected = True
        return True


def test_uia_trouve_occurrences_et_remplace(monkeypatch):
    full = "alpha alpha beta"
    value = SimpleNamespace(Value=full, SetValue=lambda v: setattr(value, "Value", v) or True)
    document = FakeRange(full, 0, len(full))
    pattern = SimpleNamespace(DocumentRange=document, GetSelection=lambda: [])
    control = SimpleNamespace(
        GetValuePattern=lambda: value,
        GetTextPattern=lambda: pattern,
        Name="document.txt",
    )
    fake = SimpleNamespace(
        GetFocusedControl=lambda: control,
        ControlFromHandle=lambda hwnd: control,
    )
    monkeypatch.setitem(sys.modules, "uiautomation", fake)
    sent = []
    monkeypatch.setattr(
        "phenix_voice.os_control.target_reader._send_inputs",
        lambda events: sent.extend(events) or len(events),
    )
    reader = UIAReader()
    reader.target_hwnd = 12345
    spans = reader.find("alpha")
    assert [(s.start, s.end) for s in spans] == [(0, 5), (6, 11)]
    assert reader.select(spans[1]) is True
    assert reader.replace(spans[0], "ALPHA") is True
    # Plus de SetValue : la plage est sélectionnée puis frappée, le curseur
    # reste donc après le texte inséré (retour 08/12).
    assert len(sent) == len("ALPHA") * 2
    assert value.Value == full
