"""Formes connues extraites de l'éditeur de vocabulaire Dragon.

Retour terrain 06/12 : l'utilisateur veut que Phénix « ne sort pas » du
vocabulaire qu'il utilise avec Dragon. Les formes sont lues dans
``user_data/dragon_vocab_clean.json`` (issu de ``tools/clean_dragon_vocab.py``),
jamais versionnées. Ce module est un **signal faible** : il aide à considérer
un mot comme connu, il ne supprime ni ne réécrit quoi que ce soit.
"""

from __future__ import annotations

import json
import unicodedata
import xml.etree.ElementTree as ET
from functools import lru_cache
from pathlib import Path

_CLEAN_PATH = Path("user_data/dragon_vocab_clean.json")
_RAW_PATH = Path("user_data/dragon_vocab_editor.json")


def normalize(value: str) -> str:
    """Clé insensible aux accents, à la casse et aux espaces (OCR)."""
    decomposed = unicodedata.normalize("NFKD", (value or "").casefold())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch) and not ch.isspace())


@lru_cache(maxsize=1)
def load_known_forms() -> frozenset[str]:
    """Formes écrites et orales propres, normalisées, ou ensemble vide."""
    path = _CLEAN_PATH if _CLEAN_PATH.exists() else _RAW_PATH
    if not path.exists():
        return frozenset()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return frozenset()
    forms: set[str] = set()
    for entry in data.get("entries", data.get("pairs", [])):
        if entry.get("suspect"):
            continue
        for field in ("written", "oral"):
            key = normalize(str(entry.get(field) or ""))
            if len(key) >= 2:
                forms.add(key)
    return frozenset(forms)


def decode_export(data: bytes) -> str:
    """Décode un export XML Dragon selon son BOM (UTF-16 LE/BE ou UTF-8)."""
    if data.startswith(b"\xff\xfe"):
        return data.decode("utf-16")
    if data.startswith(b"\xfe\xff"):
        return data.decode("utf-16-be")
    return data.decode("utf-8-sig", errors="replace")


def parse_dragon_export(path: str | Path) -> list[tuple[str, str]]:
    """Lit un export XML Dragon : liste de paires `(forme orale, forme écrite)`.

    Le format n'est pas documenté. L'export réellement observé (53
    `<Word name="…">`, aucune propriété Écrit/Oral renseignée) ne contient que
    la forme écrite ; on lit donc défensivement :
    - `name` de `<Word>` = forme écrite ;
    - attribut ou propriété enfant dont le NOM mentionne oral/spoken/pronon
      (ou « oral » en français) = forme orale.

    Une entrée sans forme orale est retournée avec `""` : l'appelant l'importe
    comme mot écrit et n'invente JAMAIS de prononciation.
    """
    text = decode_export(Path(path).read_bytes())
    root = ET.fromstring(text)
    pairs: list[tuple[str, str]] = []
    for node in root.iter("Word"):
        written = (node.attrib.get("name") or "").strip()
        oral = ""
        # Attributs directs éventuels (formats Dragon variables selon version).
        for key, value in node.attrib.items():
            key_folded = key.casefold()
            if value and any(tag in key_folded for tag in ("oral", "spoken", "pronon")):
                oral = value.strip()
        # Propriétés enfants : <Prop name="Oral" value="…"/> ou texte direct.
        for child in node:
            key_folded = (child.attrib.get("name") or child.tag or "").casefold()
            value = (child.attrib.get("value") or child.text or "").strip()
            if not value:
                continue
            if any(tag in key_folded for tag in ("oral", "spoken", "pronon")):
                oral = value
            elif not written and any(tag in key_folded for tag in ("écrit", "ecrit", "written")):
                written = value
        if written or oral:
            pairs.append((oral, written))
    return pairs


def is_known_word(word: str) -> bool:
    """Vrai si le mot (ou la forme groupée) figure dans le vocabulaire Dragon."""
    return normalize(word) in load_known_forms()


def unknown_words(text: str) -> list[str]:
    """Mots d'un texte absents du vocabulaire Dragon (diagnostic, sans effet)."""
    result: list[str] = []
    for chunk in (text or "").split():
        token = "".join(ch for ch in chunk if ch.isalpha())
        if len(token) >= 3 and not is_known_word(token):
            result.append(token)
    return result
