"""Tests de l'éditeur de vocabulaire local (issue #44).

Couvre le magasin de formes orales (création, modification, suppression,
rechargement), la fusion des sources affichées, le rafraîchissement immédiat
des caches et l'interface Qt hors écran.
"""

from __future__ import annotations

import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

from phenix_voice.postprocess import strict_lexicon
from phenix_voice.postprocess.lexical_filter import (
    invalidate_personal_vocabulary,
    load_personal_vocabulary,
)
from phenix_voice.postprocess.symbols import SpokenFormStore
from phenix_voice.postprocess.vocabulary_editor import (
    SOURCE_DRAGON_OCR,
    SOURCE_DRAGON_PERSONAL,
    SOURCE_LEARNED_RULES,
    SOURCE_SPOKEN_FORMS,
    VocabularyEditor,
)
from phenix_voice.ui.vocabulary_editor import VocabularyEditorWindow


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    """Application Qt unique pour tous les tests d'interface hors écran."""
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _write_json(path: Path, payload: dict) -> None:
    """Écrit un JSON UTF-8 en créant les dossiers parents."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def _editor(tmp_path: Path) -> VocabularyEditor:
    """Éditeur sur des chemins temporaires isolés (aucun fichier utilisateur réel)."""
    return VocabularyEditor(
        spoken_forms_path=tmp_path / "user_data" / "spoken_forms.json",
        rules_path=tmp_path / "user_data" / "learned_rules.json",
        dragon_personal_path=tmp_path / "user_data" / "dragon_vocab.json",
        dragon_ocr_paths=(tmp_path / "user_data" / "dragon_vocab_clean.json",),
    )


# --- Magasin de formes orales ------------------------------------------------


def test_store_set_pair_update_remove_and_reload(tmp_path) -> None:
    path = tmp_path / "forms.json"
    store = SpokenFormStore(path)
    assert store.set_pair("Bergune", "Berghine")
    assert store.apply("écoute Bergune s'il te plaît") == "écoute Berghine s'il te plaît"

    # Modification de la forme écrite, clé orale conservée.
    assert store.update("Bergune", "Bergune", "Berghine!")
    assert store.forms == {"Bergune": "Berghine!"}

    # Renommage de la clé orale.
    assert store.update("Bergune", "Bergoun", "Berghine")
    assert store.forms == {"Bergoun": "Berghine"}

    # Un nouveau magasin relit le disque.
    reloaded = SpokenFormStore(path)
    assert reloaded.forms == {"Bergoun": "Berghine"}

    assert store.remove("Bergoun")
    assert not store.remove("Bergoun")
    assert SpokenFormStore(path).forms == {}

    # `reload()` prend en compte une écriture externe sans redémarrage.
    _write_json(path, {"forms": {"truc": "chose"}})
    store.reload()
    assert store.forms == {"truc": "chose"}


def test_store_update_refuses_collision_and_invalid_pairs(tmp_path) -> None:
    store = SpokenFormStore(tmp_path / "forms.json")
    assert store.set_pair("un", "1")
    assert store.set_pair("deux", "2")
    assert not store.update("un", "deux", "3")  # clé déjà prise par une autre paire
    assert not store.update("absent", "trois", "3")
    assert not store.update("un", "un", "un")  # paire identique refusée
    assert not store.update("un", "a", "b")  # forme orale trop courte
    assert store.forms == {"un": "1", "deux": "2"}


# --- Lecture consolidée des sources -----------------------------------------


def test_entries_dictionary_only_by_default(tmp_path) -> None:
    """L'éditeur est un dictionnaire, pas l'historique des souffles corrigés."""
    editor = _editor(tmp_path)
    _write_json(editor.spoken_forms_path, {"forms": {"bord une": "Bordure"}})
    _write_json(
        editor.rules_path,
        {
            "word_rules": {"truc": "chose"},
            "utterance_rules": {"il fait ça": "Effacer ça"},
        },
    )
    _write_json(editor.dragon_personal_path, {"words": ["OpenCode"]})
    entries = editor.entries()
    assert [(e.spoken, e.written) for e in entries] == [("bord une", "Bordure")]
    assert all(e.source == SOURCE_SPOKEN_FORMS and e.editable for e in entries)


def test_entries_merge_all_sources_when_requested(tmp_path) -> None:
    editor = _editor(tmp_path)
    _write_json(editor.spoken_forms_path, {"forms": {"bord une": "Bordure"}})
    _write_json(
        editor.rules_path,
        {
            "word_rules": {"truc": "chose"},
            "utterance_rules": {"il fait ça": "Effacer ça"},
        },
    )
    _write_json(editor.dragon_personal_path, {"words": ["OpenCode"]})
    _write_json(
        editor.dragon_ocr_paths[0],
        {
            "entries": [
                {"written": "GPU", "oral": "jé pé u"},
                {"written": "Phénix", "oral": ""},
                {"written": "", "oral": ""},
            ]
        },
    )

    entries = editor.entries(include_learned=True, include_reference=True)
    by_source = {}
    for entry in entries:
        by_source.setdefault(entry.source, []).append(entry)

    assert [(e.spoken, e.written, e.editable) for e in by_source[SOURCE_SPOKEN_FORMS]] == [
        ("bord une", "Bordure", True)
    ]
    assert {e.spoken for e in by_source[SOURCE_LEARNED_RULES]} == {"truc", "il fait ça"}
    assert all(not e.editable for e in by_source[SOURCE_LEARNED_RULES])
    assert [(e.spoken, e.written) for e in by_source[SOURCE_DRAGON_PERSONAL]] == [("", "OpenCode")]
    assert [(e.spoken, e.written) for e in by_source[SOURCE_DRAGON_OCR]] == [
        ("jé pé u", "GPU"),
        ("", "Phénix"),
    ]


def test_entries_deduplicate_identical_pairs(tmp_path) -> None:
    editor = _editor(tmp_path)
    _write_json(editor.spoken_forms_path, {"forms": {"pareil": "Identique"}})
    _write_json(editor.rules_path, {"word_rules": {"pareil": "identique"}})
    pairs = [
        (e.spoken.casefold(), e.written.casefold()) for e in editor.entries(include_learned=True)
    ]
    assert pairs.count(("pareil", "identique")) == 1


# --- Écriture et rafraîchissement immédiat des caches -----------------------


def test_editor_crud_refreshes_caches_immediately(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    invalidate_personal_vocabulary()
    assert "zorglubien" not in load_personal_vocabulary()
    assert not strict_lexicon.is_word_known("zorglubien")

    editor = VocabularyEditor()
    assert editor.add_pair("zorglubien oral", "zorglubien")
    # Sans invalidation, le cache TTL de 30 s garderait l'ancienne valeur.
    assert "zorglubien" in load_personal_vocabulary()
    assert strict_lexicon.is_word_known("zorglubien")

    assert editor.update_pair("zorglubien oral", "zorglubien autre", "zorglubien bis")
    assert "zorglubien bis" in load_personal_vocabulary()
    assert "zorglubien" not in load_personal_vocabulary()

    assert editor.remove_pair("zorglubien autre")
    assert "zorglubien bis" not in load_personal_vocabulary()
    assert not strict_lexicon.is_word_known("zorglubien bis")
    # Nettoyage des caches globaux pour les tests suivants.
    invalidate_personal_vocabulary()
    strict_lexicon.refresh()


def test_add_pair_refuses_existing_spoken_form(tmp_path) -> None:
    editor = _editor(tmp_path)
    assert editor.add_pair("un", "1")
    assert not editor.add_pair("un", "2")
    assert editor.entries()[0].written == "1"


# --- Import XML Dragon ------------------------------------------------------


def test_import_dragon_xml_with_and_without_oral_forms(tmp_path) -> None:
    editor = _editor(tmp_path)
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<Vocabulary>"
        '<Word name="OpenCode"><Prop name="Oral" value="open code"/></Word>'
        '<Word name="GPU"/>'
        "</Vocabulary>"
    )
    export = tmp_path / "export.xml"
    export.write_text(xml, encoding="utf-8")

    assert editor.import_dragon_xml(export) == (1, 1)
    assert SpokenFormStore(editor.spoken_forms_path).forms == {"open code": "OpenCode"}
    personal = json.loads(editor.dragon_personal_path.read_text(encoding="utf-8"))
    assert personal["words"] == ["GPU"]

    # Un second import ne duplique rien.
    assert editor.import_dragon_xml(export) == (0, 0)
    assert json.loads(editor.dragon_personal_path.read_text(encoding="utf-8"))["words"] == ["GPU"]


def test_import_dragon_xml_reads_utf16_export(tmp_path) -> None:
    editor = _editor(tmp_path)
    xml = '<Vocabulary><Word name="Phénix"/></Vocabulary>'
    export = tmp_path / "export_utf16.xml"
    export.write_bytes(b"\xff\xfe" + xml.encode("utf-16-le"))
    assert editor.import_dragon_xml(export) == (0, 1)
    personal = json.loads(editor.dragon_personal_path.read_text(encoding="utf-8"))
    assert personal["words"] == ["Phénix"]


# --- Interface Qt (hors écran) ----------------------------------------------


def test_window_adds_pair_without_any_breath(qapp, tmp_path) -> None:
    editor = _editor(tmp_path)
    win = VocabularyEditorWindow(editor=editor)
    win.open_with()  # aucun souffle, aucun segment fourni
    assert win.spoken_edit.text() == ""
    assert win.written_edit.text() == ""

    win.spoken_edit.setText("Bergune")
    win.written_edit.setText("Berghine")
    win.add_btn.click()

    assert SpokenFormStore(editor.spoken_forms_path).forms == {"Bergune": "Berghine"}
    assert win.table.rowCount() == 1
    win.close()


def test_window_prefill_selection_update_and_delete(qapp, tmp_path) -> None:
    editor = _editor(tmp_path)
    assert editor.add_pair("Bergune", "Berghine")
    win = VocabularyEditorWindow(editor=editor)
    win.open_with(spoken="Bergune", written="Berghine")
    assert win.spoken_edit.text() == "Bergune"
    assert win.written_edit.text() == "Berghine"

    win.table.selectRow(0)
    assert win.update_btn.isEnabled()
    assert win.delete_btn.isEnabled()

    win.written_edit.setText("Berghine!")
    win.update_btn.click()
    assert SpokenFormStore(editor.spoken_forms_path).forms == {"Bergune": "Berghine!"}

    win.table.selectRow(0)
    win.delete_btn.click()
    assert SpokenFormStore(editor.spoken_forms_path).forms == {}
    assert win.table.rowCount() == 0
    win.close()


def test_window_filter_narrows_rows(qapp, tmp_path) -> None:
    editor = _editor(tmp_path)
    assert editor.add_pair("Bergune", "Berghine")
    assert editor.add_pair("truc", "chose")
    win = VocabularyEditorWindow(editor=editor)

    assert win.table.rowCount() == 2
    win.filter_edit.setText("berg")
    assert win.table.rowCount() == 1
    win.filter_edit.setText("source inconnue")
    assert win.table.rowCount() == 0
    win.close()


def test_window_hides_learned_history_by_default(qapp, tmp_path) -> None:
    editor = _editor(tmp_path)
    assert editor.add_pair("Bergune", "Berghine")
    _write_json(
        editor.rules_path,
        {"utterance_rules": {"il fait ça": "Effacer ça"}},
    )
    win = VocabularyEditorWindow(editor=editor)
    win.open_with()
    assert win.table.rowCount() == 1
    assert win.table.item(0, 0).text() == "Bergune"
    win.close()


def test_hud_vocabulary_button_calls_the_opener(qapp) -> None:
    """Le signal clicked(bool) ne doit pas polluer les paramètres de l'ouverture."""
    from phenix_voice.ui.hud import PhenixHUD

    opened: list[bool] = []

    def _noop(*_args: object, **_kwargs: object) -> None:
        return None

    hud = PhenixHUD(
        on_toggle_mute=_noop,
        on_toggle_sleep=_noop,
        on_open_correction=_noop,
        on_oups_scratch=_noop,
        on_select_alternative=_noop,
        on_toggle_learn_mode=_noop,
        on_apply_manual_correction=_noop,
        on_toggle_help=_noop,
        on_quit=_noop,
        on_open_vocabulary=lambda: opened.append(True),
    )
    hud.vocab_btn.click()
    assert opened == [True]
    hud.close()


def test_correction_oral_field_survives_reopen_and_feeds_the_callback(qapp) -> None:
    """Issue #44 : la forme orale saisie librement prime et n'est pas perdue au re-choix."""
    from phenix_voice.ui.hud import CorrectionWindow

    seen: list[tuple[str, str]] = []
    win = CorrectionWindow(
        on_select_alternative=lambda _index: None,
        on_toggle_learn_mode=lambda: None,
        on_apply_manual_correction=lambda _text: None,
        on_correction_text_changed=None,
        on_add_spoken_form=lambda written, heard: seen.append((written, heard)),
        on_close=lambda: None,
    )
    win.open_panel("mot", [], learn_enabled=True)
    win.spoken_form_edit.setText("forme libre")
    # Réouverture (choix d'une alternative) : le champ saisi à la main survit.
    win.open_panel("mot", ["autre"], learn_enabled=True)
    assert win.spoken_form_edit.text() == "forme libre"
    win.correction_edit.setText("écrit")
    win.add_form_btn.click()
    assert seen == [("écrit", "forme libre")]
    win.close_panel()
    assert win.spoken_form_edit.text() == ""
