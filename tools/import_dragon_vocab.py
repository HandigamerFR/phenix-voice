#!/usr/bin/env python3
"""Importe une liste de mots personnels exportée par Dragon (XML UTF-16).

Le fichier exporté par « Vocabulaire > Exporter une liste de mots et
expressions personnalisés » contient des éléments ``<Word name="…">``. Les
propriétés `Écrit/Oral` ne sont présentes que si l'utilisateur en a défini ;
quand elles sont absentes, on n'invente pas de forme orale : les mots sont
enregistrés comme vocabulaire personnel (protection contre Grammalecte et le
filtre dictionnaire), dans ``user_data/dragon_vocab.json``.

Usage :
    python tools/import_dragon_vocab.py "Documents/expressions personnelles.xml"
    python tools/import_dragon_vocab.py <fichier> --apply
"""

from __future__ import annotations

import argparse
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

DEFAULT_OUTPUT = Path("user_data/dragon_vocab.json")


def decode_export(path: Path) -> str:
    """Décodé l'export Dragon selon son BOM (UTF-16 LE/BE ou UTF-8)."""
    data = path.read_bytes()
    if data.startswith(b"\xff\xfe"):
        return data.decode("utf-16")
    if data.startswith(b"\xfe\xff"):
        return data.decode("utf-16-be")
    return data.decode("utf-8-sig", errors="replace")


def extract_words(text: str) -> list[str]:
    """Retourne les noms de mots uniques, triés, en conservant la casse Dragon."""
    root = ET.fromstring(text)
    words = {
        str(node.attrib["name"]).strip() for node in root.iter("Word") if "name" in node.attrib
    }
    words.discard("")
    return sorted(words, key=str.casefold)


def main() -> int:
    """Point d'entrée CLI : aperçu par défaut, écriture avec --apply."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="fichier XML exporté par Dragon")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--apply", action="store_true", help="écrit le fichier de vocabulaire")
    args = parser.parse_args()

    try:
        words = extract_words(decode_export(args.input))
    except (OSError, ET.ParseError, UnicodeError) as exc:
        print(f"Lecture impossible : {exc}", file=sys.stderr)
        return 1

    print(f"{len(words)} mots personnels trouvés dans {args.input.name} :")
    print("  " + ", ".join(words))
    if not args.apply:
        print("Aperçu seulement — relance avec --apply pour enregistrer.")
        return 0

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(
            {"source": args.input.name, "words": words},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"Écrit dans {args.output} (hors Git : user_data/ est ignoré).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
