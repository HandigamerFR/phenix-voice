# -*- coding: utf-8 -*-
"""Issue #26 : filtrer les suggestions, jamais le texte dicté ni le jargon personnel."""

from __future__ import annotations

from phenix_voice.postprocess.lexical_filter import (
    filter_alternatives,
    load_personal_vocabulary,
)


def valid_fr(w: str) -> bool:
    return w.casefold() in {"bonjour", "monde", "le"}


def test_filtre_les_mots_inconnus():
    alts = ["bonjour le monde", "bonjour blablabla", "monde le bonjour"]
    assert filter_alternatives(alts, valid_fr) == ["bonjour le monde", "monde le bonjour"]


def test_vocabulaire_personnel_fait_exception():
    def valid_short(w: str) -> bool:
        return w.casefold() == "bonjour"

    assert filter_alternatives(["bonjour jargon", "bonjour truc"], valid_short, {"jargon"}) == [
        "bonjour jargon"
    ]


def test_vocabulaire_charge_les_acronymes_techniques():
    words = load_personal_vocabulary()
    assert {"amd", "nvidia", "otan", "phénix"}.issubset(words)
