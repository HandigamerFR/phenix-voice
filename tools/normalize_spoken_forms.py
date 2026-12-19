#!/usr/bin/env python3
"""Normalise les paires personnelles déjà enregistrées vers le fragment minimal.

Par exemple « Je teste … Bergune. » → « Je teste … application, » devient `.` → `,`.
Le fichier d'origine est copié avec un suffixe daté avant toute écriture.
"""

from __future__ import annotations

import argparse
import json
import shutil
import time
from pathlib import Path

from phenix_voice.postprocess.lexical_filter import invalidate_personal_vocabulary
from phenix_voice.postprocess.strict_lexicon import refresh as refresh_strict
from phenix_voice.postprocess.symbols import split_spoken_fragment

DEFAULT_PATH = Path("user_data/spoken_forms.json")


def main() -> int:
    """Aperçu par défaut, écriture avec --apply."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--path", type=Path, default=DEFAULT_PATH)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    if not args.path.exists():
        print(f"Fichier absent : {args.path}")
        return 0
    data = json.loads(args.path.read_text(encoding="utf-8"))
    forms = data.get("forms")
    if not isinstance(forms, dict):
        print("Aucune paire à normaliser.")
        return 0

    changes: list[tuple[str, str, str, str]] = []
    for heard, written in list(forms.items()):
        fragment = split_spoken_fragment(str(heard), str(written))
        if fragment is not None and fragment != (heard, written):
            changes.append((str(heard), str(written), fragment[0], fragment[1]))

    for old_h, old_w, new_h, new_w in changes:
        print(f"{old_h[:70]!r} -> {old_w[:45]!r}  ==>  {new_h!r} -> {new_w!r}")
    print(f"{len(changes)} paire(s) à normaliser sur {len(forms)}.")

    if not args.apply or not changes:
        return 0

    stamp = time.strftime("%Y%m%d_%H%M%S")
    backup = args.path.with_name(f"{args.path.stem}.backup_{stamp}{args.path.suffix}")
    shutil.copy2(args.path, backup)
    for old_h, _old_w, new_h, new_w in changes:
        del forms[old_h]
        forms[new_h] = new_w
    args.path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    invalidate_personal_vocabulary()
    refresh_strict()
    print(f"Sauvegarde : {backup}")
    print(f"Fichier mis à jour : {args.path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
