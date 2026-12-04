#!/usr/bin/env python3
"""Benchmark matériel reproductible de la transcription (issue #21).

Mesure la latence sur N segments synthétiques 16 kHz, sans micro ni GPU dédié
au test : le moteur local est celui de l'application. Sortie JSON + Markdown.
La VRAM n'est pas mesurée ici (voir `tools/lora_bench.py` pour le banc ROCm) ;
le rapport le dit explicitement pour rester honnête.
"""

from __future__ import annotations

import argparse
import json
import platform
import statistics
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from phenix_voice.stt.engine import WhisperDirectMLEngine  # noqa: E402


def tone(seconds: float = 1.0) -> np.ndarray:
    t = np.arange(int(16000 * seconds)) / 16000.0
    return (0.35 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--segments", type=int, default=8)
    parser.add_argument(
        "--out", type=Path, default=ROOT / "logs" / "bench_hw.json"
    )
    args = parser.parse_args()

    engine = WhisperDirectMLEngine()
    audio = tone()
    samples: list[dict] = []
    for _ in range(args.segments):
        result = engine.transcribe(audio, initial_prompt="Phénix Voice benchmark")
        samples.append(
            {
                "total_ms": round(result.total_ms, 1),
                "encoder_ms": round(result.encoder_ms, 1),
                "decoder_ms": round(result.decoder_ms, 1),
                "provider": result.provider,
            }
        )
    latencies = [s["total_ms"] for s in samples]
    latencies_sorted = sorted(latencies)
    report = {
        "date": time.strftime("%Y-%m-%d %H:%M:%S"),
        "python": platform.python_version(),
        "system": platform.platform(),
        "machine_tested": "une seule configuration (auteur) — non generalisable",
        "provider": samples[0]["provider"] if samples else "?",
        "segments": args.segments,
        "mean_ms": round(statistics.mean(latencies), 1),
        "median_ms": round(statistics.median(latencies), 1),
        "p90_ms": round(latencies_sorted[int(0.9 * (len(latencies_sorted) - 1))], 1),
        "vram_ram": "non mesure par ce script",
        "samples": samples,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    md = args.out.with_suffix(".md")
    md.write_text(
        "# Benchmark transcription\n\n"
        f"- Date : {report['date']}\n"
        f"- Système : {report['system']} / Python {report['python']}\n"
        f"- Provider : {report['provider']}\n"
        f"- Segments : {args.segments}\n"
        f"- Médiane : **{report['median_ms']} ms** ; p90 : {report['p90_ms']} ms\n"
        "- VRAM/RAM : non mesurées par ce script (voir `tools/lora_bench.py`).\n"
        "- Configuration testée : une seule machine — non généralisable.\n",
        encoding="utf-8",
    )
    print(f"Rapport : {args.out} et {md}")
    print(f"Médiane {report['median_ms']} ms, p90 {report['p90_ms']} ms")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
