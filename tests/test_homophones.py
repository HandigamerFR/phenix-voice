# -*- coding: utf-8 -*-
"""Hypothèses d'homophones locales (retour terrain 05/12)."""

from phenix_voice.postprocess.homophones import (
    are_homophones,
    closest_known_form,
    homophone_variants,
    is_real_word,
    merge_homophone_alternatives,
    phone_key,
)
import phenix_voice.postprocess.homophones as homophone_module
from phenix_voice.postprocess.grammar import NoOpGrammarChecker
from phenix_voice.postprocess.suggestion_origins import classify_alternatives


def test_paires_courantes_sont_reconnues():
    """Les confusions les plus fréquentes sont proposées sans dépendance réseau."""
    assert are_homophones("a", "à")
    assert are_homophones("ou", "où")
    assert are_homophones("son", "sont")
    assert not are_homophones("chat", "ça")  # /ʃa/ ≠ /sa/


def test_clef_phonemique_est_identique_pour_les_homophones():
    assert phone_key("son") == phone_key("sont")
    assert phone_key("inconnuxyz") == ""


def test_variantes_remplacent_un_seul_mot_sans_changer_le_texte_source():
    text = "je suis son ami"
    variants = homophone_variants(text, max_variants=4, max_per_word=2)
    assert variants
    assert text not in variants
    assert "je suis sont ami" in variants
    assert all(variant != text for variant in variants)


def test_mot_inexistant_propose_une_forme_reelle_proche():
    """Retour 09/12 : « vergule » doit proposer « virgule » même hors MFA."""
    assert closest_known_form("Vergule") == "virgule"
    variants = homophone_variants("Vergule demande-moi", max_variants=5, max_per_word=2)
    assert "Virgule demande-moi" in variants
    assert variants[0] == "Virgule demande-moi"


def test_hypotheses_sans_mot_inexistant():
    """09/12 : le MFA contient « soest », ce n'est pas un mot français."""
    assert is_real_word("soest") is False
    assert is_real_word("c'est") is True
    variants = homophone_variants("s'est point", max_variants=5, max_per_word=2)
    assert variants[0] == "c'est point"
    assert all(is_real_word(w) for v in variants for w in v.split())
    assert "soest" not in " ".join(variants)


def test_validite_sans_mfa_ni_grammalecte(monkeypatch, tmp_path):
    """CI : MFA dérivé et Grammalecte optionnel absents, les garde-fous restent."""
    monkeypatch.setattr(homophone_module, "_MFA_PATH", tmp_path / "absent.dict")
    monkeypatch.setattr(homophone_module, "_grammar_checker", lambda: NoOpGrammarChecker())
    homophone_module.load_homophone_index.cache_clear()
    homophone_module._known_forms_index.cache_clear()
    homophone_module.is_real_word.cache_clear()
    assert is_real_word("soest") is False
    assert is_real_word("virgule") is True
    assert is_real_word("c'est") is True
    assert closest_known_form("s'est") == "c'est"
    assert homophone_variants("s'est point", max_variants=5, max_per_word=2)[0] == "c'est point"


def test_fusion_garde_les_hypotheses_stt_en_tete():
    merged = merge_homophone_alternatives(
        "je suis son ami", ["je suis son amie"], max_total=5, max_homophone=2
    )
    assert merged[0] == "je suis son amie"
    assert "je suis sont ami" in merged


def test_origine_homophone_est_badgee():
    origins = classify_alternatives("je suis son ami", ["je suis sont ami"])
    assert origins == ["homophone"]
