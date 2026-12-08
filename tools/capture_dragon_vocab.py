#!/usr/bin/env python3
"""Extrait les paires Écrit/Oral affichées par l'éditeur de vocabulaire Dragon.

Lecture par capture d'écran + OCR LOCAL (`rapidocr_onnxruntime`) : aucun
envoi d'image à un service externe, aucun clic, aucune frappe clavier. Le
défilement utilise uniquement la molette Win32 sur la zone de la liste.

Les résultats restent dans `user_data/dragon_vocab_editor.json`, dossier ignoré
par Git : aucune données propriétaire n'est versionnée dans le dépôt public.

Usage :
    python tools/capture_dragon_vocab.py --pages 3 --preview
    python tools/capture_dragon_vocab.py            # parcours complet
"""

from __future__ import annotations

import argparse
import ctypes
import json
import sys
import time
from ctypes import wintypes
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import mss
from rapidocr_onnxruntime import RapidOCR

WINDOW_TITLE = "Éditeur de vocabulaire"
OUTPUT = Path("user_data/dragon_vocab_editor.json")
# Zone de la table dans la fenêtre (pixels, relativement au coin haut-gauche).
LIST_X1, LIST_Y1, LIST_X2, LIST_Y2 = 15, 100, 392, 386
COLUMN_SPLIT = 150  # x < 150 = forme écrite, x >= 150 = forme orale
ROW_TOLERANCE = 9  # pixels d'écart maximum pour apparier les deux colonnes

from phenix_voice.postprocess.homophones import load_homophone_index  # noqa: E402

_WORDS = set(load_homophone_index()[0])


def segment_french(text: str) -> str:
    """Réinsère les espaces oubliés par l'OCR (« Aronden chef » → « A rond en chef »)."""
    tokens = [token for token in text.split() if token]
    rebuilt: list[str] = []
    for token in tokens:
        if token in _WORDS or len(token) <= 2:
            rebuilt.append(token)
            continue
        # Découpage glouton par mots connus, du plus long au plus court.
        pieces: list[str] = []
        rest = token.casefold()
        while rest:
            match = next(
                (
                    word
                    for length in range(min(20, len(rest)), 1, -1)
                    if (word := rest[:length]) in _WORDS
                ),
                None,
            )
            if match is None:
                pieces.append(rest)
                break
            pieces.append(match)
            rest = rest[len(match) :]
        rebuilt.append(" ".join(pieces))
    return " ".join(rebuilt)


user32 = ctypes.WinDLL("user32", use_last_error=True)
INPUT_MOUSE = 0
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_MOVE = 0x0001
WHEEL_DELTA = 120


class _MouseInput(ctypes.Structure):
    """Structure Win32 MOUSEINPUT pour SendInput."""

    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_void_p),
    ]


class _Input(ctypes.Structure):
    """Structure Win32 INPUT pour SendInput."""

    _fields_ = [("type", wintypes.DWORD), ("mi", _MouseInput)]


def find_editor() -> int:
    """Retourne le HWND de l'éditeur de vocabulaire ou 0."""
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    found: list[int] = []

    def callback(hwnd: int, _lparam: int) -> bool:
        if user32.IsWindowVisible(hwnd):
            length = user32.GetWindowTextLengthW(hwnd)
            if length:
                buffer = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buffer, length + 1)
                if WINDOW_TITLE in buffer.value:
                    found.append(int(hwnd))
        return True

    user32.EnumWindows(callback_type(callback), 0)
    return found[0] if found else 0


def window_rect(hwnd: int) -> tuple[int, int, int, int]:
    """Coordonnées (gauche, haut, droite, bas) de la fenêtre."""
    rect = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    return rect.left, rect.top, rect.right, rect.bottom


def capture_list(hwnd: int) -> "_Image":  # type: ignore[name-defined]  # noqa: F821
    """Capture uniquement la zone de la liste, en pixels écran."""
    from PIL import Image  # import local : dépendance d'affichage uniquement

    left, top, _right, _bottom = window_rect(hwnd)
    area = {
        "left": left + LIST_X1,
        "top": top + LIST_Y1,
        "width": LIST_X2 - LIST_X1,
        "height": LIST_Y2 - LIST_Y1,
    }
    with mss.mss() as shot:
        raw = shot.grab(area)
    return Image.frombytes("RGB", raw.size, raw.rgb)


def parse_page(ocr: RapidOCR, image: "_Image") -> list[tuple[str, str]]:  # type: ignore[name-defined]  # noqa: F821
    """Associe les formes écrites et orales par proximité verticale."""
    result, _ = ocr(image)
    written: list[tuple[float, str]] = []
    oral: list[tuple[float, str]] = []
    for box, text, score in result or []:
        y = min(point[1] for point in box)
        x = min(point[0] for point in box)
        cleaned = str(text).strip()
        if not cleaned or y < 6:  # en-tête « Forme écrite / Forme orale »
            continue
        left_column = x < COLUMN_SPLIT
        # Les cellules d'une lettre sont souvent peu confiantes mais fiables.
        minimum = 0.30 if left_column and len(cleaned) <= 2 else 0.60
        if float(score) < minimum:
            continue
        cleaned = segment_french(cleaned)
        if left_column:
            written.append((y, cleaned))
        else:
            oral.append((y, cleaned))
    pairs: list[tuple[str, str]] = []
    for y, spoken in oral:
        candidate = min(written, key=lambda item: abs(item[0] - y), default=None)
        if candidate is not None and abs(candidate[0] - y) <= ROW_TOLERANCE:
            written_text = candidate[1]
            # On écarte les lectures OCR contenant des caractères non latins.
            if all(ord(char) < 0x0370 for char in written_text + spoken):
                pairs.append((written_text, spoken))
    return pairs


def scroll(hwnd: int, notches: int) -> None:
    """Envoie `notches` crans de molette (négatif = vers le haut), sans clic."""
    left, top, _right, _bottom = window_rect(hwnd)
    user32.SetCursorPos(left + 200, top + 250)
    direction = 1 if notches > 0 else -1
    for _ in range(abs(notches)):
        event = _Input(
            type=INPUT_MOUSE,
            mi=_MouseInput(0, 0, direction * WHEEL_DELTA, MOUSEEVENTF_WHEEL, 0, None),
        )
        user32.SendInput(1, ctypes.byref(event), ctypes.sizeof(_Input))
    time.sleep(0.12)


def main() -> int:
    """Point d'entrée CLI."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pages", type=int, default=0, help="nombre de pages (0 = jusqu'à la fin)")
    parser.add_argument("--notches", type=int, default=6, help="crans de molette par page")
    parser.add_argument("--reset", action="store_true", help="remonte en haut avant de capturer")
    parser.add_argument("--preview", action="store_true", help="n'écrit pas le fichier")
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()

    hwnd = find_editor()
    if not hwnd:
        print(f"Fenêtre « {WINDOW_TITLE} » introuvable.", file=sys.stderr)
        return 1

    if args.reset:
        scroll(hwnd, 300)  # remonte largement en tête de liste
    ocr = RapidOCR()
    pairs: list[tuple[str, str]] = []
    if not args.reset and args.output.exists():
        # Reprise après interruption : on garde les paires déjà reconnues.
        try:
            saved = json.loads(args.output.read_text(encoding="utf-8"))
            pairs = [(str(p["written"]), str(p["oral"])) for p in saved.get("pairs", [])]
        except (OSError, ValueError, KeyError, TypeError):
            pairs = []
    seen = set(pairs)
    stale = 0
    page = 0

    def save() -> None:
        """Écrit un point de reprise (jamais versionné : user_data/ est ignoré)."""
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            json.dumps(
                {
                    "source": WINDOW_TITLE,
                    "pairs": [{"written": w, "oral": o} for w, o in pairs],
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

    while args.pages == 0 or page < args.pages:
        page += 1
        found = parse_page(ocr, capture_list(hwnd))
        new = [pair for pair in found if pair not in seen]
        for pair in new:
            seen.add(pair)
            pairs.append(pair)
        if page % 50 == 0:
            save()
            print(
                f"page {page}: {len(found)} lignes, {len(new)} nouvelles, "
                f"{len(pairs)} accumulées",
                flush=True,
            )
        if not new:
            stale += 1
            if stale >= 4 and args.pages == 0:
                break
        else:
            stale = 0
        scroll(hwnd, -args.notches)

    if args.preview:
        print(f"APERÇU : {len(pairs)} paires distinctes")
        for written, spoken in pairs[:40]:
            print(f"  {written!r} -> {spoken!r}")
        return 0

    save()
    print(f"{len(pairs)} paires écrites dans {args.output} (hors Git).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
