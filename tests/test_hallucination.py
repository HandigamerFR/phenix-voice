# -*- coding: utf-8 -*-
"""Filtre des hallucinations de sous-titrage (retour terrain 14/11 et 05/12)."""

from phenix_voice.postprocess.hallucination import (
    filter_hallucinations,
    is_hallucination,
)


def test_phrase_radio_canada_est_rejetee():
    """Le segment parasite observé dans les journaux ne doit jamais être injecté."""
    assert is_hallucination("Sous-titrage Société Radio-Canada")
    assert is_hallucination("sous-titrage Radio-Canada")
    assert is_hallucination("SOUS TITRAGE RADIO CANADA")


def test_dictee_ordinaire_est_conservee():
    """Le filtre reste étroit : une dictée normale, même courte, passe."""
    assert not is_hallucination("Bonjour")
    assert not is_hallucination("Il y a des segments")
    assert not is_hallucination("")


def test_alternatives_parasites_sont_ecartees():
    """Les hypothèses de sous-titrage ne doivent pas réapparaître dans la boîte."""
    result = filter_hallucinations([" sous-titrage Radio-Canada", " une phrase"])
    assert result == [" une phrase"]
