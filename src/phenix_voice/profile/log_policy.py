"""Politique de journalisation et purge des données sensibles (issue #20).

Mode privé (`PHENIX_PRIVATE=1`) : on ne garde que les erreurs, jamais le texte
dicté ni la voix. Tout reste local ; aucun réseau, aucun chiffrement requis pour
le prototype — la purge est le premier garde-fou.
"""

from __future__ import annotations

import os
import time
from pathlib import Path

# Actions conservées même en mode privé : diagnostics d'erreur uniquement.
ERROR_ACTIONS = frozenset(
    {
        "exception",
        "replay_failed",
        "focus_restore_failed",
        "focus_restore_error",
        "grammar_check_failed",
        "dictation_log_failed",
        "cleanup_failed",
        "unknown_command",
        "correction_target_not_found",
        "profile_restore_not_found",
    }
)


def private_mode(enabled: bool | None = None) -> bool:
    """Vrai si le mode privé est demandé par l'environnement ou l'appelant."""
    if enabled is not None:
        return enabled
    return os.environ.get("PHENIX_PRIVATE", "0") == "1"


def should_log_action(action: str, enabled: bool | None = None) -> bool:
    """En mode privé, seules les erreurs sont journalisées."""
    return not private_mode(enabled) or action in ERROR_ACTIONS


def should_log_segment(enabled: bool | None = None) -> bool:
    """En mode privé, aucun segment (texte + WAV) n'est conservé."""
    return not private_mode(enabled)


def purge_old_files(
    paths: list[Path], max_days: int = 30, max_mb: int = 200, now: float | None = None
) -> list[Path]:
    """Supprime les fichiers les plus anciens au-delà de l'âge OU du volume.

    Les WAV sont traités en premier (données vocales les plus sensibles).
    Retourne la liste des fichiers supprimés.
    """
    current = time.time() if now is None else now
    candidates = [p for p in paths if p.is_file()]
    wavs = sorted(
        (p for p in candidates if p.suffix.lower() == ".wav"),
        key=lambda p: p.stat().st_mtime,
    )
    others = sorted(
        (p for p in candidates if p.suffix.lower() != ".wav"),
        key=lambda p: p.stat().st_mtime,
    )
    ordered = wavs + others

    expired = [p for p in ordered if (current - p.stat().st_mtime) / 86400 > max_days]
    total_mb = sum(p.stat().st_size for p in ordered) / (1024 * 1024)
    over = max(0, int((total_mb - max_mb) * 1024 * 1024))
    removed: list[Path] = []
    for path in expired:
        try:
            path.unlink()
            removed.append(path)
        except OSError:
            continue
    for path in ordered:
        if over <= 0 or path in removed or not path.exists():
            continue
        size = path.stat().st_size
        try:
            path.unlink()
            removed.append(path)
            over -= size
        except OSError:
            continue
    return removed
