# -*- coding: utf-8 -*-
"""Mode strict opt-in : seules les formes connues peuvent être écrites."""

import phenix_voice.postprocess.homophones as homophone_module
import phenix_voice.postprocess.strict_lexicon as strict


def test_commandes_et_vocabulaire_personnel_sont_autorises():
    """Les commandes vitales ne doivent jamais être rejetées par le mode strict."""
    assert strict.missing_words("Effacer ça") == []
    assert strict.missing_words("Phénix repos") == []
    assert strict.missing_words("Corrigez le mot Whisper") == []
    assert strict.is_word_known("whisper") is True


def test_mots_inconnus_sont_signales():
    strict.refresh()  # éviter un cache construit par un autre test
    assert strict.missing_words("vergule et sangnt") == ["vergule", "sangnt"]
    assert strict.missing_words("l'application fonctionne") == []


def test_rabattement_general_sur_une_forme_proche():
    """Aucun cas particulier : la règle générale quite « vergule » en « virgule »."""
    text, repairs = strict.repair_text("vergule et sangnt")
    assert text == "virgule et sangnt"
    assert repairs == [("vergule", "virgule")]
    assert strict.best_replacement("sangnt") is None  # ambigu : on n'écrit rien


def test_lexique_strict_sans_mfa_derive(monkeypatch, tmp_path):
    """CI : le MFA ignoré par Git est absent ; les mots courants restent connus."""
    monkeypatch.setattr(homophone_module, "_MFA_PATH", tmp_path / "absent.dict")
    strict.refresh()
    assert strict.is_word_known("et") is True
    assert strict.missing_words("vergule et sangnt") == ["vergule", "sangnt"]


def test_ajout_de_mot_rafraichit_le_cache(monkeypatch):
    """Un mot ajouté par épellation devient connu immédiatement."""
    monkeypatch.setattr(strict, "load_personal_vocabulary", lambda: {"nouveaumot"})
    strict.refresh()
    assert strict.is_word_known("nouveaumot") is True
