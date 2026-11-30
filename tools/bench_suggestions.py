#!/usr/bin/env python3
"""Bench local des suggestions de correction (issue #23-f).

Compare le décodage glouton avec le mode beam optionnel sur des segments WAV
réels, et mesure :
- latence totale et surcoût `beam_ms` ;
- présence de la réponse attendue dans les 3 et 9 premières suggestions ;
- origine de chaque suggestion (`stt-unit`, `stt-combo`, `agreement`, `symbol`).

Usage :
    python tools/bench_suggestions.py --wav seg_xxx.wav --expected "corriger ça"
    python tools/bench_suggestions.py --wav a.wav --expected "mot A" \
        --wav b.wav --expected "mot B" --beam --json bench.json

100 % local : aucun appel réseau si les modèles sont déjà présents.
"""

from __future__ import annotations

import argparse
import json
import sys
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from phenix_voice.postprocess.suggestion_metrics import (  # noqa: E402
    top_k_contains,
    quality_counts,
)
from phenix_voice.postprocess.suggestion_origins import classify_alternatives  # noqa: E402
from phenix_voice.stt.engine import WhisperDirectMLEngine  # noqa: E402


def read_wav_mono(path: Path) -> np.ndarray:
    """Lit un WAV PCM16 mono et le convertit en float32 dans [-1, 1]."""
    with wave.open(str(path), "rb") as wf:
        if wf.getnchannels() != 1 or wf.getsampwidth() != 2:
            raise ValueError(f"{path} : attendu WAV mono PCM16")
        pcm = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16)
    return pcm.astype(np.float32) / 32768.0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wav", action="append", required=True, type=Path)
    parser.add_argument(
        "--expected",
        action="append",
        default=[],
        help="réponse attendue, une par WAV (ordre d'apparition)",
    )
    parser.add_argument("--prompt", default=None, help="contexte injecté dans l'initial_prompt")
    parser.add_argument("--repeat", type=int, default=1, help="répétitions par segment et par mode")
    parser.add_argument("--beam", action="store_true", help="comparer aussi PHENIX_BEAM=1")
    parser.add_argument("--model", default="onnx-community/whisper-large-v3-turbo")
    parser.add_argument("--json", type=Path, default=None, help="fichier de rapport JSON")
    args = parser.parse_args()

    if args.expected and len(args.expected) != len(args.wav):
        parser.error("--expected doit contenir une valeur par --wav")

    print("Chargement du moteur local (modèles en cache)...", flush=True)
    engine = WhisperDirectMLEngine(repo_id=args.model)
    rows: list[dict] = []
    modes = ["greedy", "beam"] if args.beam else ["greedy"]

    for idx, wav in enumerate(args.wav):
        audio = read_wav_mono(wav)
        expected = args.expected[idx] if idx < len(args.expected) else ""
        for mode in modes:
            for rep in range(args.repeat):
                result = engine.transcribe(
                    audio, initial_prompt=args.prompt, beam_alternatives=(mode == "beam")
                )
                origins = classify_alternatives(result.text, result.alternatives)
                row = {
                    "wav": str(wav),
                    "mode": mode,
                    "rep": rep + 1,
                    "text": result.text,
                    "total_ms": round(result.total_ms, 1),
                    "beam_ms": round(result.beam_ms, 1),
                    "top3": top_k_contains(result.alternatives, expected, 3) if expected else None,
                    "top9": top_k_contains(result.alternatives, expected, 9) if expected else None,
                    "origins": quality_counts(origins),
                    "alternatives": result.alternatives[:9],
                }
                rows.append(row)
                print(
                    f"{wav.name:24s} {mode:6s} #{rep + 1}  "
                    f"{result.total_ms:6.0f} ms (beam {result.beam_ms:5.0f})  "
                    f"top3={row['top3']} top9={row['top9']}  "
                    f"origines={row['origins']}  « {result.text} »",
                    flush=True,
                )

    if args.json:
        args.json.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Rapport JSON : {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
