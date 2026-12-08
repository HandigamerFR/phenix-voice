#!/usr/bin/env python3
"""Met en quarantaine les corrections validées avec l'ancien système.

Retour terrain 08/12 : l'utilisateur a validé des corrections avec un système
de correction encore bancal. Ces couples audio/texte ne doivent pas alimenter
un futur fine-tuning. Rien n'est supprimé : tout est déplacé dans un dossier
horodaté, réversible.

Déplacements :
- `user_data/corrections_learned/corrections_log.jsonl` et les `.wav` ;
- `user_data/language_model.json` (qui a été semé avec ces phrases).
"""

from __future__ import annotations

import shutil
import time
from pathlib import Path

LEARNED = Path("user_data/corrections_learned")
MODEL = Path("user_data/language_model.json")


def main() -> int:
    """Déplace les artefacts sans les détruire."""
    stamp = time.strftime("%Y%m%d_%H%M%S")
    quarantine = LEARNED / f"quarantine_{stamp}"
    quarantine.mkdir(parents=True, exist_ok=True)

    moved = 0
    for path in sorted(LEARNED.iterdir()):
        if path.is_file() and (path.name == "corrections_log.jsonl" or path.suffix == ".wav"):
            shutil.move(str(path), str(quarantine / path.name))
            moved += 1
    if MODEL.exists():
        shutil.move(str(MODEL), str(MODEL.with_name(f"language_model.quarantine_{stamp}.json")))
        moved += 1

    print(f"{moved} fichier(s) déplacés dans {quarantine} et/ou en quarantaine du modèle.")
    print(
        "Aucune donnée supprimée. Rien n'est réutilisé tant que PHENIX_USE_VALIDATED_CORRECTIONS=0."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
