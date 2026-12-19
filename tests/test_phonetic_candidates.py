# -*- coding: utf-8 -*-
"""Tests du prior de fréquence et des candidats phonétiques (issue #39)."""

from __future__ import annotations

import phenix_voice.postprocess.phonetic_candidates as candidates


def test_frequencies_come_from_versioned_lexicon() -> None:
    frequencies = candidates.load_frequencies()
    assert frequencies["diverses"] > frequencies["verses"] > 0
    assert "bergune" not in frequencies


def test_least_frequent_word_limits_the_phrase() -> None:
    assert candidates.phrase_frequency("Dix verses") < candidates.phrase_frequency("diverses")
    assert candidates.phrase_frequency("Dix verses") == candidates.word_frequency("verses")


def test_phonetic_candidates_include_the_collapsed_form() -> None:
    """« dix verses » et « diverses » ont la même clé phonétique approximative."""
    found = candidates.phonetic_candidates("Dix verses")
    assert "diverses" in found
    assert "divers" not in found  # la désinence du mot entendu doit être conservée


def test_rescore_applies_only_on_a_clear_frequency_gap() -> None:
    assert candidates.rescore_phonetic("Dix verses")[0] == "diverses"
    # « dix verres » est une expression plausible : le seul prior de fréquence
    # ne suffit pas, le contexte de phrase reste nécessaire.
    assert candidates.rescore_phonetic("Dix verres")[0] == "Dix verres"
    assert candidates.rescore_phonetic("Parandise firmante")[0] == "Parandise firmante"


def test_rescore_without_resource_changes_nothing(monkeypatch, tmp_path) -> None:
    """Sans ressource versionnée, le prototype reste neutre (CI comprise)."""
    monkeypatch.setattr(candidates, "_RESOURCES", tmp_path)
    candidates.load_frequencies.cache_clear()
    candidates._rough_index.cache_clear()
    try:
        assert candidates.load_frequencies() == {}
        assert candidates.rescore_phonetic("Dix verses")[0] == "Dix verses"
    finally:
        candidates.load_frequencies.cache_clear()
        candidates._rough_index.cache_clear()
