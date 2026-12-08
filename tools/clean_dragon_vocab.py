#!/usr/bin/env python3
"""Nettoie l'extraction OCR du vocabulaire Dragon et signale les artefacts.

Les captures peuvent insérer des espaces dans un mot (« pro ce dee » pour
« procédé »). On recolle les fragments quand le résultat existe dans les
ressources locales (MFA, Lexique383, vocabulaire personnel). Ce qui ne peut pas
être validé est conservé tel quel mais marqué `suspect` — jamais supprimé
silencieusement.

Sortie : `user_data/dragon_vocab_clean.json` (ignoré par Git).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from phenix_voice.postprocess.agreement import load_agreement_lexicon  # noqa: E402
from phenix_voice.postprocess.homophones import load_homophone_index  # noqa: E402
from phenix_voice.postprocess.lexical_filter import load_personal_vocabulary  # noqa: E402

SOURCE = Path("user_data/dragon_vocab_editor.json")
OUTPUT = Path("user_data/dragon_vocab_clean.json")
_REPEAT = re.compile(r"(.)\1{5,}")


def fold(text: str) -> str:
    """Normalise pour comparer indépendamment des accents, casse et espaces."""
    decomposed = unicodedata.normalize("NFKD", (text or "").casefold())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch) and not ch.isspace())


def reference_forms() -> dict[str, str]:
    """Clé normalisée → forme canonique (accentuée si le dictionnaire la connaît)."""
    forms: dict[str, str] = {}

    def add(word: str) -> None:
        key = fold(word)
        if len(key) >= 2 and (key not in forms or len(word) < len(forms[key])):
            forms[key] = word

    for word in load_homophone_index()[0]:
        add(word)
    for family in load_agreement_lexicon().values():
        for word in family:
            add(word)
    for word in load_personal_vocabulary():
        add(word)
    return forms


def clean(text: str, forms: dict[str, str]) -> tuple[str, bool]:
    """Répare les espaces OCR ; retourne `(texte_nettoyé, artefact_suspect)`."""
    raw = (text or "").strip()
    if not raw:
        return "", True
    compact = fold("".join(raw.split()))
    repaired = forms.get(compact)
    if repaired is None and len(compact) >= 4:
        # L'OCR double parfois une lettre finale (« pro ce dee » → procedee).
        # Une seule suppression suffit à retrouver « procédé ».
        repaired = next(
            (
                forms[candidate]
                for index in range(len(compact))
                if (candidate := compact[:index] + compact[index + 1 :]) in forms
            ),
            None,
        )
    if repaired is not None:
        return repaired, False
    suspect = (
        len(raw) > 60
        or bool(_REPEAT.search(raw))
        or (" " in raw and len(raw) < 5)
        or not any(ch.isalpha() for ch in raw)
    )
    return raw, suspect


def main() -> int:
    """Point d'entrée CLI."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=SOURCE)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()

    try:
        data = json.loads(args.source.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"Lecture impossible : {exc}", file=sys.stderr)
        return 1

    forms = reference_forms()
    entries: list[dict] = []
    suspects: list[dict] = []
    for pair in data.get("pairs", []):
        written, suspect_w = clean(str(pair.get("written", "")), forms)
        oral, suspect_o = clean(str(pair.get("oral", "")), forms)
        item = {
            "written": written,
            "oral": oral,
            "suspect": bool(suspect_w or suspect_o),
        }
        entries.append(item)
        if item["suspect"]:
            suspects.append(item)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(
            {"source": args.source.name, "entries": entries},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"{len(entries)} entrées, {len(suspects)} suspectes → {args.output}")
    for item in suspects[:30]:
        print(f"  {item['written']!r} -> {item['oral']!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
