#!/usr/bin/env python3
"""Compile les fréquences de Lexique383 vers une ressource versionnée compacte.

Source : Lexique383.tsv (CC BY-SA 4.0, voir LICENSE-CC-BY-SA-4.0.txt).
Seules les colonnes `ortho` et les fréquences livres/sous-titres sont gardées ;
aucune donnée personnelle, aucun mot absent de la langue.

Usage : python tools/build_french_frequencies.py <chemin>/Lexique383.tsv
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from pathlib import Path

DESTINATION = (
    Path(__file__).resolve().parents[1]
    / "src"
    / "phenix_voice"
    / "resources"
    / "french_frequencies.tsv"
)


def main() -> int:
    """Lit le TSV source et écrit `french_frequencies.tsv` (mot + fréquence)."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Lexique383.tsv non compressé")
    args = parser.parse_args()

    totals: dict[str, float] = defaultdict(float)
    with args.source.open(encoding="utf-8", errors="replace") as handle:
        header = handle.readline().rstrip("\n").split("\t")
        ortho_idx = header.index("ortho")
        book_idx = header.index("freqlivres")
        film_idx = header.index("freqfilms2")
        for line in handle:
            fields = line.rstrip("\n").split("\t")
            if len(fields) <= max(ortho_idx, book_idx, film_idx):
                continue
            word = fields[ortho_idx].strip()
            if not word:
                continue
            try:
                frequency = float(fields[book_idx] or 0) + float(fields[film_idx] or 0)
            except ValueError:
                continue
            # Les formes rares (fréquence 0) sont gardées : elles sont de vrais
            # mots français et doivent rester décodables, contrairement aux
            # pseudo-mots que la contrainte doit bloquer.
            totals[word] = totals.get(word, 0.0) + frequency

    lines = [
        "# Fréquences Lexique383 (CC BY-SA 4.0) — livres + sous-titres.",
        "# Source : http://www.lexique.org/databases/Lexique383/Lexique383.zip",
        "# Généré par tools/build_french_frequencies.py ; aucune donnée personnelle.",
        "# format : mot<TAB>fréquence cumulée",
    ]
    lines.extend(f"{word}\t{totals[word]:.2f}" for word in sorted(totals, key=str.casefold))
    DESTINATION.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"{len(totals)} formes écrites dans {DESTINATION}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
