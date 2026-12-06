"""Snapshots / points de restauration du profil vocal et journal de session avec audio.

Objectifs :
- Garder une trace des dictées (audio + texte reconnu/injecté) pour le développement,
  avec une rotation bornée pour ne pas saturer le disque.
- Journaliser les actions d'injection/frappes (par action) et les commandes reconnues
  pour diagnostiquer les écarts entre audio, reconnaissance et texte réellement envoyé.
- Permettre la sauvegarde et la restauration du profil vocal (règles apprises,
  corrections apprises, calibration) avant/après des opérations sensibles.

Place dans le pipeline : couche transverse, appelée par le contrôleur avant les
opérations sensibles (« Corriger & Apprendre », rechargement de profil) et par
la boucle de dictée pour journaliser chaque segment.
Entrées : audio PCM + textes arbitrés/injectés, noms d'instantanés.
Sorties : fichiers sur disque (instantanés, WAV de session, journaux JSONL)
et booléens de succès (`create_snapshot`, `restore_snapshot`).
"""

from __future__ import annotations

import ctypes
import shutil
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import wave

from phenix_voice.profile.log_policy import should_log_action, should_log_segment
from phenix_voice.profile.log_writer import AsyncWriter

try:
    _user32 = ctypes.WinDLL("user32", use_last_error=True)
except Exception:
    _user32 = None


@dataclass
class SnapshotInfo:
    """Métadonnées lisibles d'un instantané (pour l'UI / la liste des sauvegardes)."""

    name: str
    path: Path
    created_at: str
    size_bytes: int


# Contenu d'un instantané : répertoires copiés en entier + fichier de règles
# apprises — c'est l'état minimal du profil vocal à restaurer.
PROFILE_DIRS = (
    "user_data/calibration",
    "user_data/corrections_learned",
)
PROFILE_FILES = ("user_data/learned_rules.json",)


class ProfileSnapshotManager:
    """Crée et restaure des instantanés du profil vocal (règles, corrections, calibration)."""

    def __init__(self, snapshots_dir: str | Path = "user_data/snapshots") -> None:
        """Définit le dossier où les instantanés sont créés (créé à la demande)."""
        self.snapshots_dir = Path(snapshots_dir)

    def create_snapshot(self, label: str = "") -> SnapshotInfo | None:
        """Copie les éléments du profil dans un dossier horodaté ; `None` si échec.

        `label` est assaini (caractères alphanumériques, `-`, `_`, 40 max) pour
        rester utilisable en nom de dossier.
        """
        try:
            self.snapshots_dir.mkdir(parents=True, exist_ok=True)
            ts = time.strftime("%Y%m%d_%H%M%S")
            safe_label = "".join(
                ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in label.strip()
            )[:40]
            name = f"{ts}" + (f"_{safe_label}" if safe_label else "")
            dest = self.snapshots_dir / name
            dest.mkdir(parents=True, exist_ok=True)

            for rel_dir in PROFILE_DIRS:
                # Chemins relatifs à la racine de travail du processus.
                src = Path(rel_dir)
                if src.exists():
                    shutil.copytree(src, dest / src.name, dirs_exist_ok=True)
            for rel_file in PROFILE_FILES:
                src = Path(rel_file)
                if src.exists():
                    shutil.copy2(src, dest / src.name)

            size_bytes = sum(p.stat().st_size for p in dest.rglob("*") if p.is_file())
            return SnapshotInfo(
                name=name,
                path=dest,
                created_at=time.strftime("%Y-%m-%d %H:%M:%S"),
                size_bytes=size_bytes,
            )
        except Exception:
            return None

    def list_snapshots(self) -> list[SnapshotInfo]:
        """Liste les instantanés existants, du plus récent au plus ancien (par nom)."""
        infos: list[SnapshotInfo] = []
        if not self.snapshots_dir.exists():
            return infos
        for p in sorted(self.snapshots_dir.iterdir(), key=lambda x: x.name, reverse=True):
            if not p.is_dir():
                continue
            size_bytes = sum(f.stat().st_size for f in p.rglob("*") if f.is_file())
            infos.append(
                SnapshotInfo(
                    name=p.name,
                    path=p,
                    created_at=time.strftime(
                        "%Y-%m-%d %H:%M:%S", time.localtime(p.stat().st_mtime)
                    ),
                    size_bytes=size_bytes,
                )
            )
        return infos

    def restore_snapshot(self, name: str) -> bool:
        """Restaure l'instantané `name` par-dessus le profil courant.

        Les répertoires cibles existants sont remplacés (suppression puis
        recopie) ; retour `False` si l'instantané n'existe pas ou en cas d'erreur.
        """
        snap = self.snapshots_dir / name
        if not snap.exists():
            return False
        try:
            for rel_dir in PROFILE_DIRS:
                src = snap / Path(rel_dir).name
                if src.exists():
                    dest = Path(rel_dir)
                    if dest.exists():
                        shutil.rmtree(dest, ignore_errors=True)
                    shutil.copytree(src, dest)
            for rel_file in PROFILE_FILES:
                src = snap / Path(rel_file).name
                if src.exists():
                    dest = Path(rel_file)
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src, dest)
            return True
        except Exception:
            return False


class SessionTraceLogger:
    """Journalise les dictées avec audio (rotation bornée) pour le développement."""

    def __init__(
        self,
        audio_dir: str | Path = "user_data/session_audio",
        log_path: str | Path = "logs/session_trace.jsonl",
        max_audio_files: int = 300,
    ) -> None:
        """Configure les emplacements de session et la rotation des WAV.

        `max_audio_files` : plafond de fichiers audio conservés (les plus
        anciens sont supprimés à chaque nouvel enregistrement).
        """
        self.audio_dir = Path(audio_dir)
        self.log_path = Path(log_path)
        self.max_audio_files = max_audio_files
        self._writer = AsyncWriter()
        self._since_prune = 0

    def close(self) -> None:
        """Vide la file du writer asynchrone et ferme ses handles."""
        self._writer.close()

    def log(
        self,
        audio_pcm: np.ndarray | None,
        raw_stt: str,
        arbitrated: str,
        intent: str,
        injected: str,
        alternatives: list[str] | None = None,
        extra: dict | None = None,
    ) -> str | None:
        """Journalise un segment complet (audio + les 4 étages de texte) ; retourne l'horodatage.

        `audio_pcm` : signal float32 16 kHz mono (sauvegardé en WAV, ignoré si
        vide) ; `raw_stt` texte brut du STT ; `arbitrated` après arbitrage ;
        `intent` intention reconnue ; `injected` texte réellement envoyé ;
        `alternatives` : 4 premières retenues ; `extra` : champs additionnels.
        Retourne l'horodatage `YYYYmmdd_HHMMSS` du segment, ou `None` si la
        journalisation a échoué (jamais d'exception propagée).
        """
        if not should_log_segment():
            return None
        ts = time.strftime("%Y%m%d_%H%M%S")
        record = {
            "ts": ts,
            "clock": time.strftime("%H:%M:%S"),
            "raw_stt": raw_stt,
            "arbitrated": arbitrated,
            "intent": intent,
            "injected": injected,
            "alts": (alternatives or [])[:4],
            "audio": str(self.audio_dir / f"seg_{ts}.wav") if audio_pcm is not None else None,
        }
        if extra:
            record.update(extra)

        def task() -> None:
            try:
                if audio_pcm is not None and len(audio_pcm) > 0:
                    self.audio_dir.mkdir(parents=True, exist_ok=True)
                    wav_path = Path(record["audio"])
                    pcm16 = np.clip(audio_pcm * 32767.0, -32768, 32767).astype(np.int16)
                    with wave.open(str(wav_path), "wb") as wf:
                        wf.setnchannels(1)
                        wf.setsampwidth(2)
                        wf.setframerate(16000)
                        wf.writeframes(pcm16.tobytes())
                self._writer.write_jsonl_now(self.log_path, record)
                self._since_prune += 1
                # Plus de `glob` + `stat` sur ~300 fichiers à chaque segment.
                if self._since_prune >= 20:
                    self._since_prune = 0
                    self._prune_audio()
            except (OSError, TypeError, ValueError):
                return

        self._writer.submit(task)
        return ts

    def _prune_audio(self) -> None:
        """Supprime les WAV les plus anciens au-delà de `max_audio_files` (best-effort)."""
        try:
            files = sorted(
                self.audio_dir.glob("seg_*.wav"),
                key=lambda p: p.stat().st_mtime,
            )
            excess = len(files) - self.max_audio_files
            for p in files[: max(0, excess)]:
                try:
                    p.unlink()
                except OSError:
                    # Un fichier déjà supprimé ne doit pas interrompre la rotation.
                    pass
        except OSError:
            pass


def _get_foreground_window_info() -> tuple[int, str]:
    """HWND + titre de la fenêtre au premier plan (repli `(0, "")` hors Windows/erreur)."""
    if _user32 is None:
        return 0, ""
    try:
        hwnd = int(_user32.GetForegroundWindow() or 0)
        if not hwnd:
            return 0, ""
        buf = ctypes.create_unicode_buffer(512)
        _user32.GetWindowTextW(hwnd, buf, 512)
        return hwnd, (buf.value or "").strip()
    except Exception:
        return 0, ""


class InjectionTraceLogger:
    """Journal de session des actions d'injection/frappes (par action) et des commandes reconnues."""

    def __init__(
        self,
        log_path: str | Path = "logs/injection_trace.jsonl",
        session_id: str | None = None,
    ) -> None:
        """Ouvre un journal JSONL par session ; `session_id` auto-généré si non fourni."""
        self.log_path = Path(log_path)
        self.session_id = session_id or time.strftime("session_%Y%m%d_%H%M%S")
        self._current_segment: dict | None = None
        self._writer = AsyncWriter()
        self._foreground_cache: tuple[float, int, str] | None = None

    def close(self) -> None:
        """Vide la file du writer asynchrone et ferme ses handles."""
        self._writer.close()

    def set_segment_context(
        self,
        segment_ts: str | None = None,
        audio: str | None = None,
        intent: str | None = None,
        raw_stt: str | None = None,
        arbitrated: str | None = None,
    ) -> None:
        """Associe le contexte du segment courant aux prochaines actions journalisées.

        Chaque `log_action` suivant réutilise ce contexte (jusqu'à l'appel de
        `clear_segment_context`) : on peut ainsi relier chaque frappe injectée
        au segment dicté qui l'a produit.
        """
        self._current_segment = {
            "segment_ts": segment_ts,
            "audio": audio,
            "intent": intent,
            "raw_stt": raw_stt,
            "arbitrated": arbitrated,
        }

    def clear_segment_context(self) -> None:
        """Dissocie le contexte de segment (fin du segment dicté)."""
        self._current_segment = None

    def set_foreground(self, hwnd: int, title: str) -> None:
        """Reçoit la fenêtre active calculée par le thread GUI (évite un appel Win32)."""
        self._foreground_cache = (time.monotonic(), int(hwnd or 0), str(title or ""))

    def _foreground_cached(self) -> tuple[int, str]:
        """HWND/titre mis en cache 5 s : évite un appel Win32 à chaque événement.

        Retour terrain 06/12 : `GetForegroundWindow`/`GetWindowTextW` sur une
        fenêtre Chromium occupée bloquait le thread STT au milieu d'un souffle.
        """
        now = time.monotonic()
        cached = self._foreground_cache
        if cached is not None and now - cached[0] < 5.0:
            return cached[1], cached[2]
        result = _get_foreground_window_info()
        self._foreground_cache = (now, result[0], result[1])
        return result

    def log_action_now(self, action: str, **details) -> None:
        """Écrit une ligne JSONL SYNCHRONEMENT, sans appel Win32 (diagnostic).

        Utilisé pour les étapes `stt_stage` : même si l'application est tuée,
        la dernière étape atteinte reste dans le journal.
        """
        if not should_log_action(action):
            return
        try:
            record = {
                "ts": time.strftime("%Y%m%d_%H%M%S"),
                "clock": time.strftime("%H:%M:%S"),
                "mono": round(time.monotonic(), 6),
                "session_id": self.session_id,
                "action": action,
            }
            for key, value in details.items():
                if value is not None:
                    record[key] = value
            self._writer.write_jsonl_now(self.log_path, record)
        except (OSError, TypeError, ValueError):
            pass

    def log_action(self, action: str, **details) -> None:
        """Ajoute une ligne JSONL : horodatage, fenêtre active, contexte + `details`.

        `action` : libellé de l'action (« inject », « backspace », commande…) ;
        `details` : champs additionnels (les valeurs `None` sont ignorées).
        Aucune exception propagée : un problème de journalisation ne doit pas
        interrompre la dictée.
        """
        if not should_log_action(action):
            return
        try:
            hwnd, title = self._foreground_cached()
            record = {
                "ts": time.strftime("%Y%m%d_%H%M%S"),
                "clock": time.strftime("%H:%M:%S"),
                "mono": round(time.monotonic(), 6),
                "session_id": self.session_id,
                "action": action,
                "target_hwnd": hwnd,
                "target_window": title[:200],
            }
            if self._current_segment:
                record.update({k: v for k, v in self._current_segment.items() if v is not None})
            for k, v in details.items():
                if v is not None:
                    record[k] = v
            self._writer.write_jsonl(self.log_path, record)
        except (OSError, TypeError, ValueError):
            # Journaliser ne doit jamais interrompre la dictée.
            pass
