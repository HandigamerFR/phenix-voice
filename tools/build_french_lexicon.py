#!/usr/bin/env python3
"""Construit une base de français VERSIONNEE, sans donnée de profil utilisateur.

Sources exclusives : `lexique_accords.tsv` (Lexique383, CC BY-SA 4.0),
`french_common_words.txt` et `pluriels_irreguliers.txt`. Aucun fichier de
`user_data/`, aucun fichier MFA dérivé, aucun export Dragon.
"""

from __future__ import annotations

from pathlib import Path

RESOURCES = Path(__file__).resolve().parents[1] / "src" / "phenix_voice" / "resources"


def _words_from_lines(path: Path) -> set[str]:
    """Mots des lignes texte (une ligne = un mot ou plusieurs séparés par des espaces)."""
    if not path.exists():
        return set()
    words: set[str] = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("#") or not line.strip():
            continue
        words.update(part.strip() for part in line.split() if part.strip())
    return words


def main() -> int:
    """Écrit `resources/french_lexicon.txt` et affiche un résumé."""
    words: set[str] = set()
    accords = RESOURCES / "lexique_accords.tsv"
    if accords.exists():
        for line in accords.read_text(encoding="utf-8").splitlines():
            words.update(part.strip() for part in line.split("\t") if part.strip())
    words.update(_words_from_lines(RESOURCES / "french_common_words.txt"))
    words.update(_words_from_lines(RESOURCES / "pluriels_irreguliers.txt"))

    output = RESOURCES / "french_lexicon.txt"
    ordered = sorted(words, key=lambda word: (word.casefold(), word))
    header = [
        "# Base française locale, reconstruite à partir de ressources versionnées.",
        "# Sources : Lexique383 / lexique_accords.tsv (CC BY-SA 4.0, voir LICENSE-CC-BY-SA-4.0.txt),",
        "#           french_common_words.txt, pluriels_irreguliers.txt.",
        "# Aucune donnée personnelle, aucun export Dragon, aucun MFA dérivé.",
    ]
    output.write_text("\n".join(header + ordered) + "\n", encoding="utf-8")
    print(f"{len(ordered)} mots écrits dans {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
