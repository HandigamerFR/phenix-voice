# -*- coding: utf-8 -*-
"""Base française versionnée : commune à tous les contributeurs."""

from pathlib import Path

import phenix_voice.postprocess.homophones as homophones
import phenix_voice.postprocess.strict_lexicon as strict


def test_lexicon_versionne_contient_le_francais_courant() -> None:
    path = Path(homophones.__file__).resolve().parent.parent / "resources" / "french_lexicon.txt"
    assert path.exists()
    words = {
        word.casefold()
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
        for word in line.split()
    }
    for word in ("bonjour", "virgule", "chevaux", "bonsoir"):
        assert word in words, word
    for word in ("bergune", "poin", "pouin", "soest"):
        assert word not in words, word


def test_lexique_strict_reste_valable_sans_mfa(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(homophones, "_MFA_PATH", tmp_path / "absent.dict")
    strict.refresh()
    assert strict.is_word_known("virgule") is True
    assert strict.is_word_known("vergule") is False
    assert strict.is_word_known("Bergune") is False
