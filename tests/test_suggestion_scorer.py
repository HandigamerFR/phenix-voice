# -*- coding: utf-8 -*-
"""Chantier cœur : classement des suggestions par pertinence contextuelle."""

from __future__ import annotations

from collections import Counter

from phenix_voice.postprocess.suggestion_scorer import (
    choose_best_text,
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


def test_frequences_lues_depuis_le_journal(tmp_path, monkeypatch):
    monkeypatch.setenv("PHENIX_USE_VALIDATED_CORRECTIONS", "1")
    log = tmp_path / "trace.jsonl"
    log.write_text(
        '{"action":"replace_last_inject","text":" une phrase dictee"}\n',
        encoding="utf-8",
    )
    assert load_choice_frequencies(log)["dictee"] == 1


def test_frequences_mises_en_cache_mais_rafraichies(tmp_path, monkeypatch):
    """Une nouvelle correction validée doit être visible malgré le cache."""
    monkeypatch.setenv("PHENIX_USE_VALIDATED_CORRECTIONS", "1")
    log = tmp_path / "trace.jsonl"
    log.write_text(
        '{"action":"replace_last_inject","text":" une phrase dictee"}\n', encoding="utf-8"
    )
    assert load_choice_frequencies(log)["dictee"] == 1
    assert load_choice_frequencies(log)["dictee"] == 1  # cache
    with log.open("a", encoding="utf-8") as fh:
        fh.write('{"action":"replace_last_inject","text":" une autre dictee"}\n')
    # On simule l'expiration du TTL (30 s en production).
    monkeypatch.setattr("phenix_voice.postprocess.suggestion_scorer._FREQUENCY_TTL_S", 0.0)
    assert load_choice_frequencies(log)["dictee"] == 2


def test_indice_pluriel_favorise_la_forme_plurielle():
    """Première tranche #39 : le contexte pèse faiblement sur le classement."""
    kwargs = dict(base="petit", context="", personal_words=set(), is_valid=lambda _w: True)
    plural = score_candidate("petits", context_features={"plural": True}, **kwargs)
    singular = score_candidate("petite", context_features={"plural": True}, **kwargs)
    assert plural > singular
    # Sans indice, les deux formes sont équivalentes.
    assert score_candidate("petits", **kwargs) == score_candidate("petite", **kwargs)


def test_frequences_desactivees_par_defaut(tmp_path):
    """Les validations de l'ancien système ne sont plus utilisées aveuglément."""
    log = tmp_path / "trace.jsonl"
    log.write_text('{"action":"replace_last_inject","text":" dictee"}\n', encoding="utf-8")
    assert not load_choice_frequencies(log)


def test_dictee_directe_remplace_si_marge_suffisante():
    base = "une phrase dicter"
    context = "une phrase dictee"
    chosen, changed = choose_best_text(
        base, ["une phrase dictee"], base, context, set(), valid, Counter(), None
    )
    assert changed is True
    assert chosen == "une phrase dictee"


def test_dictee_directe_garde_le_texte_stt_sans_marge():
    chosen, changed = choose_best_text(
        "bonjour", ["bonjour !"], "bonjour", "", set(), valid, Counter(), None
    )
    assert changed is False
    assert chosen == "bonjour"


def test_rerank_ne_change_pas_un_mot_outil():
    """05/12 : « est toujours bancale » devenait « et toujours bancal »."""
    chosen, changed = choose_best_text(
        "est toujours bancale",
        ["et toujours bancale"],
        "est toujours bancale",
        "et toujours bancale",
        set(),
        lambda _w: True,
        Counter(),
        None,
    )
    assert changed is False
    assert chosen == "est toujours bancale"


def test_rerank_ne_corrige_pas_une_adresse():
    """05/12 : « @gmail.com » devenait « @gemmail.com »."""
    chosen, changed = choose_best_text(
        "adresse @gmail.com",
        ["adresse @gemmail.com"],
        "adresse @gmail.com",
        "",
        set(),
        lambda _w: True,
        Counter(),
        None,
    )
    assert changed is False
    assert chosen == "adresse @gmail.com"


def test_rerank_ne_passe_pas_une_initiale_en_majuscules():
    """05/12 : « Une remarque » devenait « UN remarque »."""
    chosen, changed = choose_best_text(
        "Une remarque",
        ["UN remarque"],
        "Une remarque",
        "",
        set(),
        lambda _w: True,
        Counter(),
        None,
    )
    assert changed is False
    assert chosen == "Une remarque"
