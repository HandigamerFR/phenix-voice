#!/usr/bin/env python3
"""Mesure le prototype de reclassement sur les cas du banc (issue #39).

Pas de GPU, pas d'audio : le banc teste la décision texte à partir du `raw_stt`
journalisé, pour isoler le gain du prior de fréquence du gain acoustique.
Les segments WAV restent rejouables avec `tools/bench_suggestions.py`.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from phenix_voice.postprocess.phonetic_candidates import (  # noqa: E402
    phonetic_candidates,
    phrase_frequency,
    rescore_phonetic,
)


def main() -> int:
    """Affiche, pour chaque cas, les candidats et la décision du prototype."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--cases",
        type=Path,
        default=ROOT / "tests" / "fixtures" / "hypothesis_cases.json",
    )
    args = parser.parse_args()

    data = json.loads(args.cases.read_text(encoding="utf-8"))
    hits = 0
    for case in data["cases"]:
        heard = case["raw_stt"]
        expected = case["expected"].casefold()
        candidates = phonetic_candidates(heard)
        chosen, changed, reason = rescore_phonetic(heard)
        hit = chosen.casefold() == expected
        hits += int(hit)
        print(f"{case['id']:26s} {heard!r} (fréquence {phrase_frequency(heard):.2f})")
        print(f"  candidats : {candidates[:5]}")
        print(f"  retenu    : {chosen!r} {'OK' if hit else 'manqué'} {reason}")
        if not hit:
            print(f"  attendu   : {case['expected']!r} — {case['note']}")
    print(f"\n{hits}/{len(data['cases'])} cas résolus par le prior de fréquence seul.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
