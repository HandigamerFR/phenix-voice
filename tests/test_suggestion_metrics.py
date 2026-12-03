# -*- coding: utf-8 -*-
"""Issue #23-f : la qualité se mesure au top-3, pas au remplissage 9/9."""

from __future__ import annotations

from phenix_voice.postprocess.suggestion_metrics import (
    exclude_seen,
    normalize_answer,
    quality_counts,
    top_k_contains,
)


def test_normalise_accents_et_casse():
    assert normalize_answer("Corriger Ça !") == "corriger ca"


def test_top3_trouve_la_bonne_reponse_memes_avec_accents():
    alts = ["corrige ça", "corrriger ça", "Corrigé ça", "CORRIGER ÇA"]
    assert top_k_contains(alts, "corriger ça", 3) is False  # 4e choix seulement
    assert top_k_contains(alts, "corriger ça", 4) is True


def test_top3_avec_attendu_vide():
    assert top_k_contains(["mot"], "", 3) is False


def test_quality_counts():
    assert quality_counts(["stt-unit", "stt-unit", "agreement", "symbol"]) == {
        "stt-unit": 2,
        "agreement": 1,
        "symbol": 1,
    }


def test_rediter_nede_propose_pas_les_memes_hypotheses():
    assert exclude_seen(["Bonjour", "Bonsoir", "Bonjour !"], {"bonjour"}) == [
        "Bonsoir",
        "Bonjour !",
    ]
