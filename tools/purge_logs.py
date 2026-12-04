#!/usr/bin/env python3
"""Purge des journaux et WAV de dictée (issue #20).

Par défaut : simulation (`--apply` pour supprimer réellement). Les WAV sont
traités en premier, puis les JSONL, du plus ancien au plus récent.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from phenix_voice.profile.log_policy import purge_old_files  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, default=30, help="âge maximum en jours")
    parser.add_argument("--max-mb", type=int, default=200, help="volume maximum en Mo")
    parser.add_argument("--apply", action="store_true", help="supprimer réellement")
    args = parser.parse_args()

    roots = [Path("logs"), Path("user_data/session_audio")]
    files = [p for root in roots if root.exists() for p in root.rglob("*")]
    if args.apply:
        removed = purge_old_files(files, max_days=args.days, max_mb=args.max_mb)
    else:
        removed = [
            p
            for p in files
            if p.is_file() and (p.stat().st_size > 0 or p.suffix.lower() == ".wav")
        ][:3]
        print("Simulation : aucun fichier supprimé. Utilisez --apply.")
    for path in removed:
        print(f"  {path}")
    print(f"{len(removed)} fichier(s) concerné(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
