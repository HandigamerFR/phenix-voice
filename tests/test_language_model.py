# -*- coding: utf-8 -*-
"""Modèle de langue local : affinage sur corrections validées uniquement."""

from __future__ import annotations

from phenix_voice.postprocess.language_model import (
    LocalLanguageModel,
    validated_sentences,
)


def test_une_phrase_validee_augmente_le_score(tmp_path):
    model = LocalLanguageModel(tmp_path / "lm.json")
    before = model.score("une phrase dictee")
    for _ in range(5):
        model.observe("une phrase dictee")
    after = model.score("une phrase dictee")
    assert after >= before
    assert model.bigrams.get("une\tphrase", 0) == 5


def test_seules_les_corrections_validees_sont_lues(tmp_path):
    corrections = tmp_path / "corrections_log.jsonl"
    injections = tmp_path / "trace.jsonl"
    corrections.write_text(
        '{"corrected_text":"une phrase dictee"}\n', encoding="utf-8"
    )
    injections.write_text(
        '{"action":"replace_last_inject","text":" une autre phrase"}\n'
        '{"action":"inject_text","text":" texte brut avec faute"}\n',
        encoding="utf-8",
    )
    texts = validated_sentences(corrections, injections)
    assert texts == ["une phrase dictee", " une autre phrase"]
    assert all("texte brut" not in t for t in texts)


def test_persistence_du_modele(tmp_path):
    path = tmp_path / "lm.json"
    first = LocalLanguageModel(path)
    first.observe("bonjour le monde")
    second = LocalLanguageModel(path)
    assert second.unigrams.get("bonjour") == 1
