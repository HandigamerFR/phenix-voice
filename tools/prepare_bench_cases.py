#!/usr/bin/env python3
"""Prépare la liste des cas du banc de suggestions depuis les journaux (issue #23).

Pour chaque correction validée (`replace_last_inject` / `replace_last_n`), on
récupère le WAV du souffle et le texte corrigé attendu. Aucune donnée n'est
envoyée sur le réseau ; le rapport reste dans le dossier temporaire local.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--limit", type=int, default=10, help="nombre de cas récents à retenir"
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=Path.home() / ".local" / "share" / "opencode" / "bench_cases.json",
        help="fichier JSON de sortie",
    )
    args = parser.parse_args()

    events: list[dict] = []
    path = ROOT / "logs" / "injection_trace.jsonl"
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            event = json.loads(line)
        except Exception:
            continue
        events.append(event)

    # Les événements de correction portent l'heure de validation, pas le WAV
    # d'origine. On utilise donc `session_trace.jsonl` : chaque souffle y a son
    # WAV, le texte finalement accepté et les alternatives proposées.
    samples: list[dict] = []
    trace = ROOT / "logs" / "session_trace.jsonl"
    for line in trace.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            event = json.loads(line)
        except Exception:
            continue
        if not event.get("audio"):
            continue
        expected = (event.get("injected") or "").strip()
        if expected and (event.get("alts") or []):
            samples.append({"wav": str(event["audio"]), "expected": expected})

    selected = samples[-args.limit :]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(selected, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"{len(selected)} cas écrits dans {args.out}")
    for case in selected:
        print(f"  {case['wav']} -> {case['expected'][:80]!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
