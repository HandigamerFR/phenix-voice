#!/usr/bin/env python3
"""Retire du dictionnaire MFA dérivé les entrées qui ne sont pas des mots français.

Le fichier `corpus/french_mfa_ext.dict` vient du modèle MFA générique (107 000
lignes) : il contient des noms propres, des mots étrangers, des abréviations et
des marqueurs comme `[bracketed]`. Rien de tout cela ne vient des dictées de
l'utilisateur. Cet outil produit `corpus/french_mfa_clean.dict`, utilisé en
priorité par `homophones.load_homophone_index()` ; le vocabulaire personnel
est conservé par `is_real_word()`, qui sert d'autorité commune.

Fichier dérivé, non versionné (comme l'original).
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from phenix_voice.postprocess.homophones import is_real_word  # noqa: E402

SOURCE = ROOT / "corpus" / "french_mfa_ext.dict"
DESTINATION = ROOT / "corpus" / "french_mfa_clean.dict"


def main() -> int:
    """Écrit le dictionnaire nettoyé et affiche le nombre d'entrées retirées."""
    if not SOURCE.exists():
        print(f"Source absente : {SOURCE}")
        return 0
    kept: list[str] = []
    removed: set[str] = set()
    for line in SOURCE.read_text(encoding="utf-8", errors="replace").splitlines():
        fields = line.split("\t")
        if not fields or not fields[0].strip():
            continue
        word = fields[0].strip()
        if is_real_word(word):
            kept.append(line)
        else:
            removed.add(word.casefold())
    DESTINATION.write_text("\n".join(kept) + "\n", encoding="utf-8")
    print(f"{len(kept)} lignes conservées, {len(removed)} mots retirés.")
    print(f"Exemples retirés : {sorted(removed)[:12]}")
    print(f"Écrit : {DESTINATION}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
