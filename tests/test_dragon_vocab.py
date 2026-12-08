# -*- coding: utf-8 -*-
"""Import de la liste personnelle exportée par Dragon."""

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
