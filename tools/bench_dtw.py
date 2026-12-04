#!/usr/bin/env python3
"""Micro-benchmark de la distance DTW : double boucle vs DP vectorisée (issue #14).

Vérifie l'identité stricte des distances et mesure le gain sur des séquences
de tailles comparables aux empreintes OTAN (pas de GPU, pas de réseau).
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from phenix_voice.audio.fingerprints import (  # noqa: E402
    _dtw_cosine_distance_legacy,
    dtw_cosine_distance,
)


def main() -> int:
    rng = np.random.default_rng(7)
    pairs = [
        (rng.normal(size=(24, 80)), rng.normal(size=(26, 80))),
        (rng.normal(size=(35, 80)), rng.normal(size=(40, 80))),
        (rng.normal(size=(120, 80)), rng.normal(size=(125, 80))),
    ]
    for a, b in pairs:
        a = (a / np.linalg.norm(a, axis=1, keepdims=True)).astype(np.float32)
        b = (b / np.linalg.norm(b, axis=1, keepdims=True)).astype(np.float32)
        fast = dtw_cosine_distance(a, b)
        slow = _dtw_cosine_distance_legacy(a, b)
        assert fast == slow, (fast, slow)

        t0 = time.perf_counter()
        for _ in range(50):
            _dtw_cosine_distance_legacy(a, b)
        legacy_ms = (time.perf_counter() - t0) * 1000 / 50

        t0 = time.perf_counter()
        for _ in range(50):
            dtw_cosine_distance(a, b)
        vector_ms = (time.perf_counter() - t0) * 1000 / 50
        print(
            f"{a.shape[0]}x{a.shape[1]} vs {b.shape[0]}x{b.shape[1]} : "
            f"legacy {legacy_ms:.3f} ms, vectorise {vector_ms:.3f} ms "
            f"(x{legacy_ms / vector_ms:.1f}), distance {fast:.6f}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
