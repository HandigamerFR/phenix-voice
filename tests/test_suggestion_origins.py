# -*- coding: utf-8 -*-
"""Issue #23-a : origine des suggestions affichées dans « Corriger ça »."""

from __future__ import annotations

from phenix_voice.postprocess.suggestion_origins import (
    classify_alternatives,
    sort_by_origin,
)


def test_agreement_variant_est_etiquette():
    base = "Deux dictées focales."
    assert classify_alternatives(base, ["Deux dictées focale."]) == ["agreement"]


def test_substitution_stt_unitaire_est_etiquetee():
    assert classify_alternatives("Corriger ça", ["corrige ça"]) == ["stt-unit"]


def test_combinaison_stt_est_etiquetee():
    base = "Deux dictées focales."
    assert classify_alternatives(base, ["2ux dictées voccales."]) == ["stt-combo"]


def test_choix_de_symbole_est_etiquete():
    base = "cent euro"
    alts = ["cent €", "cent euro"]
    assert classify_alternatives(base, alts, alts) == ["symbol", "symbol"]


def test_liste_vide_et_alignement():
    assert classify_alternatives("Mot", []) == []
    origines = classify_alternatives("Mot", ["Mot,", "MOT"], [])
    assert origines == ["stt-unit", "stt-unit"]
    assert len(origines) == 2


def test_les_combinaisons_passent_apres_les_substitutions_unitaires():
    base = "Deux dictées focales."
    alts = ["2ux dictées voccales.", "Deux dictées focales,", "Deux dictées focale."]
    assert sort_by_origin(base, alts) == [
        "Deux dictées focales,",
        "Deux dictées focale.",
        "2ux dictées voccales.",
    ]
