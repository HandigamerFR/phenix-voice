# -*- coding: utf-8 -*-
"""Chantier cœur : classement des suggestions par pertinence contextuelle."""

from __future__ import annotations

from collections import Counter

from phenix_voice.postprocess.suggestion_scorer import (
    load_choice_frequencies,
    rank_alternatives,
    score_candidate,
)


def valid(word: str) -> bool:
    return word.casefold() in {"une", "phrase", "dictee", "dictée", "autre"}


def test_le_contexte_favorise_l_hypothese_qui_le_recoupe():
    base = "une phrase dicter"
    context = "une phrase dictee"
    a = score_candidate("une phrase dictee", base, context, set(), valid)
    b = score_candidate("une phrase autre", base, context, set(), valid)
    assert a > b


def test_la_frequence_des_corrections_validees_favorise_le_mot_appris():
    base = "mot"
    freq = Counter({"dictee": 5})
    a = score_candidate("dictee", base, "", set(), valid, freq)
    b = score_candidate("autre", base, "", set(), valid, freq)
    assert a > b


def test_combinaisons_relegees_en_fin():
    result = rank_alternatives(
        ["mot composé", "mot simple"],
        "mot",
        "",
        set(),
        lambda _w: True,
        Counter(),
        ["stt-combo", "stt-unit"],
    )
    assert result[0] == "mot simple"


def test_frequences_lues_depuis_le_journal(tmp_path):
    log = tmp_path / "trace.jsonl"
    log.write_text(
        '{"action":"replace_last_inject","text":" une phrase dictee"}\n',
        encoding="utf-8",
    )
    assert load_choice_frequencies(log)["dictee"] == 1
