# -*- coding: utf-8 -*-
"""Import de la liste personnelle exportée par Dragon."""

import json

import phenix_voice.postprocess.dragon_vocab as dragon
from tools.import_dragon_vocab import decode_export, extract_words


def test_export_utf16_est_lu(tmp_path):
    """Dragon exporte en UTF-16 avec BOM et des éléments <Word name=...>."""
    xml = (
        '<?xml version="1.0" encoding="utf-16"?>'
        '<WordExport User="Laurent">'
        '<Word name="PowerShell"></Word><Word name="Winamax"></Word>'
        '<Word name="Émojis"></Word><Word name="PowerShell"></Word>'
        "</WordExport>"
    )
    path = tmp_path / "export.xml"
    path.write_bytes(xml.encode("utf-16"))
    words = extract_words(decode_export(path))
    assert words == ["PowerShell", "Winamax", "Émojis"]


def test_formes_connues_sont_normalisees(monkeypatch, tmp_path):
    """Le signal faible ignore accents, casse et espaces insérés par l'OCR."""
    path = tmp_path / "dragon.json"
    path.write_text(
        json.dumps(
            {
                "entries": [
                    {"written": "procédé", "oral": "procédé", "suspect": False},
                    {"written": "whisper", "oral": "whisper", "suspect": False},
                    {"written": "gu l", "oral": "gu l", "suspect": True},
                ]
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(dragon, "_CLEAN_PATH", path)
    monkeypatch.setattr(dragon, "_RAW_PATH", tmp_path / "absent.json")
    dragon.load_known_forms.cache_clear()
    assert dragon.is_known_word("Pro Ce De") is True
    assert dragon.is_known_word("WHISPER") is True
    assert dragon.is_known_word("gu l") is False  # suspect exclu
    assert dragon.unknown_words("bonjour ver gule") == ["bonjour", "ver", "gule"]
