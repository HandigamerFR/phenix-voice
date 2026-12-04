"""Reconnaissance d'empreintes acoustiques directes (Log-Mel + Dynamic Time Warping)
pour protéger les commandes vitales (« Écoute », « Au repos », « Corriger ça », « Oups »)
contre toute dérive du moteur de transcription textuelle.

Place dans le pipeline : **étage 1** — court-circuit : si un segment correspond
fortement à une empreinte enregistrée, la commande est arbitrée ici même si le
moteur STT (étage 2) a dérivé ou n'a rien compris.

Entrées : segment audio mono 16 kHz float32 court (≤ 2,5 s).
Sorties : `(texte_attendu, distance_dtw)` si l'empreinte est sous le seuil,
sinon `None` — le flux part alors vers le moteur STT.
"""

from __future__ import annotations

import json
import wave
from pathlib import Path

import numpy as np

from phenix_voice.audio.vad import CHUNK_SAMPLES, SileroVAD
from phenix_voice.stt.mel import compute_log_mel_spectrogram


def _extract_compact_mel_embedding(audio_pcm: np.ndarray) -> np.ndarray:
    """Extrait une séquence compacte de vecteurs Mel normalisés (L2 par trame) sur la partie active."""
    audio = np.asarray(audio_pcm, dtype=np.float32).reshape(-1)
    peak = float(np.max(np.abs(audio))) if len(audio) > 0 else 0.0
    if peak > 1e-4:
        # AGC : même cible de gain que le STT (0,85 pleine échelle) pour comparer
        # des enregistrements faits à des volumes différents.
        audio = audio * (0.85 / peak)

    # Découper aux bornes d'énergie vocale pour aligner le début et la fin du mot
    frame_len = 400  # trames de 25 ms (n_fft 400 à 16 kHz)
    hop = 160  # pas de 10 ms
    if len(audio) < frame_len:
        audio = np.pad(audio, (0, frame_len - len(audio)))

    # Au moins 10 trames (100 ms) : en dessous, le DTW n'a pas assez de matière.
    n_frames = max(10, int(np.ceil(len(audio) / hop)))
    # 80 bandes Mel suffisent ici (le STT en utilise 128) : calcul plus léger.
    mel = compute_log_mel_spectrogram(audio, n_mels=80, target_frames=n_frames)[0]  # (80, T)

    # Sous-échantillonnage temporel par facteur 2 (pas de 20 ms) pour un DTW ultra-rapide (< 1 ms)
    mel_ds = mel[:, ::2].T  # (T', 80)
    # Centrage-réduction par canal + normalisation L2 par trame
    mel_ds = mel_ds - np.mean(mel_ds, axis=0, keepdims=True)
    norms = np.linalg.norm(mel_ds, axis=1, keepdims=True) + 1e-6
    return (mel_ds / norms).astype(np.float32)


def dtw_cosine_distance(seq_a: np.ndarray, seq_b: np.ndarray) -> float:
    """Calcule la distance DTW normalisée (dans [0, 2], 0 = identique) entre deux séquences (N, D) et (M, D)."""
    n, m = len(seq_a), len(seq_b)
    if n == 0 or m == 0:
        return 2.0
    # Ratio de durée trop différent -> rejet rapide (2,2 : seuil empirique au-delà
    # duquel les deux segments ne peuvent plus être le même mot).
    if max(n, m) / max(1, min(n, m)) > 2.2:
        return 2.0

    # Sur de courtes séquences, la double boucle Python est plus rapide que
    # l'anti-diagonale vectorisée (overhead numpy) : on choisit le chemin selon
    # la taille, avec une identité stricte des distances dans les deux cas.
    if n * m < 6000:
        return _dtw_cosine_distance_legacy(seq_a, seq_b)

    # Matrice de coût cosinus : 1 - (A @ B.T)
    cost = 1.0 - np.clip(seq_a @ seq_b.T, -1.0, 1.0)
    # DP amorcé en (0, 0) avec +inf ailleurs : le bord de matrice interdit tout
    # chemin qui ne partirait pas du point de départ.
    dtw = np.full((n + 1, m + 1), np.inf, dtype=np.float32)
    dtw[0, 0] = 0.0

    # DP vectorisée par anti-diagonale : toutes les cases i+j=diag sont mises à
    # jour en une opération numpy au lieu d'une double boucle Python (issue #14).
    for diag in range(2, n + m + 1):
        # j = diag - i doit rester dans [1, m] et i dans [1, n].
        i_start = max(1, diag - m)
        i_end = min(n, diag - 1)
        if i_start > i_end:
            continue
        i = np.arange(i_start, i_end + 1)
        j = diag - i
        best = np.minimum(
            np.minimum(dtw[i - 1, j], dtw[i, j - 1]), dtw[i - 1, j - 1]
        )
        dtw[i, j] = cost[i - 1, j - 1] + best

    # Normalisation par la longueur théorique du chemin (n + m) : des segments
    # de durées différentes restent comparables sur la même échelle [0, 2].
    return float(dtw[n, m] / (n + m))


def _dtw_cosine_distance_legacy(seq_a: np.ndarray, seq_b: np.ndarray) -> float:
    """Référence en double boucle, conservée pour vérifier l'identité des distances (issue #14)."""
    n, m = len(seq_a), len(seq_b)
    if n == 0 or m == 0:
        return 2.0
    if max(n, m) / max(1, min(n, m)) > 2.2:
        return 2.0
    cost = 1.0 - np.clip(seq_a @ seq_b.T, -1.0, 1.0)
    dtw = np.full((n + 1, m + 1), np.inf, dtype=np.float32)
    dtw[0, 0] = 0.0
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            dtw[i, j] = cost[i - 1, j - 1] + min(
                dtw[i - 1, j], dtw[i, j - 1], dtw[i - 1, j - 1]
            )
    return float(dtw[n, m] / (n + m))


def _best_template_match(
    templates: dict[str, tuple[str, np.ndarray]],
    emb: np.ndarray,
    distance_threshold: float,
) -> tuple[str, float] | None:
    """Distance DTW minimale contre `templates` — partagé commandes vitales / lettres OTAN."""
    best_text: str | None = None
    best_dist = 999.0
    for _, (expected_text, ref_emb) in templates.items():
        dist = dtw_cosine_distance(emb, ref_emb)
        if dist < best_dist:
            best_dist = dist
            best_text = expected_text
    if best_text is not None and best_dist <= distance_threshold:
        return best_text, best_dist
    return None


class AcousticCommandProtector:
    """Compare un segment audio court aux empreintes vocales enregistrées par l'utilisateur
    dans `user_data/calibration/manifest.json`.

    Deux répertoires d'empreintes coexistent dans le même manifeste :
    - `cmd_*` : commandes vitales (« Oups », « Corriger ça »…) → arbitrage ;
    - `nato_*` : les 26 mots OTAN dits avec la voix de l'utilisateur (studio mixte)
      → **filet acoustique du mode épellation** quand le STT n'a rien compris.
    """

    def __init__(
        self,
        manifest_path: str | Path = "user_data/calibration/manifest.json",
        distance_threshold: float = 0.11,
        command_distance_threshold: float = 0.135,
    ) -> None:
        """Prépare le protecteur et charge les empreintes déjà enregistrées.

        :param manifest_path: manifeste du studio d'étalonnage (échantillons + textes attendus).
        :param distance_threshold: distance DTW maximale pour les lettres OTAN (défaut 0,11).
        :param command_distance_threshold: distance pour les commandes vitales (0,135) — un peu
            plus large : la voix fatiguée déforme « Couper Phénix » en « Coupé Phénix ».
        """
        self.manifest_path = Path(manifest_path)
        self.distance_threshold = distance_threshold
        self.command_distance_threshold = command_distance_threshold
        self.templates: dict[str, tuple[str, np.ndarray]] = {}
        self.nato_templates: dict[str, tuple[str, np.ndarray]] = {}
        self.reload_templates()

    def reload_templates(self) -> None:
        """Charge et pré-calcule les empreintes (commandes vitales + lettres OTAN)."""
        self.templates.clear()
        self.nato_templates.clear()
        if not self.manifest_path.exists():
            return

        with open(self.manifest_path, encoding="utf-8") as f:
            data = json.load(f)

        vad = SileroVAD()
        for item in data.get("samples", []):
            item_id = item.get("id", "")
            if item_id.startswith("cmd_"):
                target = self.templates
            elif item_id.startswith("nato_"):
                target = self.nato_templates
            else:
                # corpus_*, phrase_*, punct_* : ni commande vitale, ni lettre OTAN
                continue
            wav_path = Path(item.get("norm_wav", ""))
            if not wav_path.exists():
                continue
            with wave.open(str(wav_path), "rb") as wf:
                pcm = (
                    np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32)
                    / 32768.0
                )
            vad.reset_states()
            probs = [
                vad.process_chunk(pcm[i : i + CHUNK_SAMPLES])
                for i in range(0, len(pcm), CHUNK_SAMPLES)
            ]
            # 0,35 : seuil Silero de « parole détectée » (plus permissif que le
            # 0,5 par défaut) pour ne pas rater un début de commande.
            active = [i for i, p in enumerate(probs) if p >= 0.35]
            if active:
                # Marge de contexte : 4 chunks (128 ms) avant et 6 (192 ms)
                # après la parole, pour stabiliser l'alignement DTW.
                s = max(0, (active[0] - 4) * CHUNK_SAMPLES)
                e = min(len(pcm), (active[-1] + 6) * CHUNK_SAMPLES)
                pcm = pcm[s:e]

            emb = _extract_compact_mel_embedding(pcm)
            target[item_id] = (item["expected_text"], emb)

    def match_command(self, audio_pcm: np.ndarray, sr: int = 16000) -> tuple[str, float] | None:
        """Si `audio_pcm` (<= 2,5 s) correspond à une commande vitale enregistrée,
        retourne `(expected_text, distance_dtw)`, sinon `None`.
        """
        if not self.templates:
            return None
        dur_s = len(audio_pcm) / sr
        # Une commande dite avec une voix fatiguée peut durer jusqu'à 2,5 s ;
        # au-delà, on laisse le STT décider (bornes OTAN identiques).
        if dur_s < 0.25 or dur_s > 2.5:
            return None

        emb = _extract_compact_mel_embedding(audio_pcm)
        return _best_template_match(self.templates, emb, self.command_distance_threshold)

    def match_nato_letter(self, audio_pcm: np.ndarray, sr: int = 16000) -> tuple[str, float] | None:
        """Filet acoustique du mode épellation : compare le segment aux 26 mots OTAN
        enregistrés avec la voix de l'utilisateur (studio mixte).

        Retourne `(mot_otan, distance_dtw)` — ex. `("Mike", 0.11)` — que l'appelant
        convertit ensuite en lettre via `text_to_nato_spelling`. `None` si aucune
        empreinte n'est proche (ou si le studio n'a pas encore enregistré les lettres).
        Lettres dites lentement acceptées (jusqu'à 2,5 s).
        """
        if not self.nato_templates:
            return None
        dur_s = len(audio_pcm) / sr
        # Fenêtre élargie (jusqu'à 2,5 s) : les lettres OTAN sont dites lentement.
        if dur_s < 0.2 or dur_s > 2.5:
            return None

        emb = _extract_compact_mel_embedding(audio_pcm)
        return _best_template_match(self.nato_templates, emb, self.distance_threshold)
