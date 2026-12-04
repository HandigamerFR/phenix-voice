"""Petit modèle de langue local qui s'affine avec les corrections validées.

Ce n'est PAS un LLM : un comptage de bigrammes avec lissage, stocké dans
`user_data/language_model.json`. La base générale vient des moteurs déjà locaux
(Lexique383 / Grammalecte) ; le modèle n'apprend **que** sur du texte validé par
l'utilisateur, jamais sur le brut du STT (sinon on renforcerait ses erreurs).
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Iterable

_WORD_RE = re.compile(r"[A-Za-zÀ-ÿŒœÆæ]+(?:['’][A-Za-zÀ-ÿŒœÆæ]+)*")


def _key(word: str) -> str:
    return (word or "").casefold()


def tokens(text: str) -> list[str]:
    """Mots d'un texte, ponctuation exclue."""
    return [m.group(0) for m in _WORD_RE.finditer(text or "")]


def validated_sentences(
    corrections_log: str | Path = "user_data/corrections_learned/corrections_log.jsonl",
    injection_log: str | Path = "logs/injection_trace.jsonl",
) -> list[str]:
    """Textes que l'utilisateur a effectivement corrigés/validés (jamais le brut STT)."""
    results: list[str] = []
    for path in (Path(corrections_log), Path(injection_log)):
        if not path.exists():
            continue
        try:
            for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
                try:
                    event = json.loads(line)
                except Exception:
                    continue
                if path.name == "corrections_log.jsonl" and event.get("corrected_text"):
                    results.append(str(event["corrected_text"]))
                elif event.get("action") == "replace_last_inject" and event.get("text"):
                    results.append(str(event["text"]))
        except OSError:
            continue
    return results


class LocalLanguageModel:
    """Bigrammes locaux, mis à jour uniquement sur validation explicite."""

    def __init__(self, path: str | Path = "user_data/language_model.json") -> None:
        self.path = Path(path)
        self.unigrams: dict[str, int] = {}
        self.bigrams: dict[str, int] = {}
        self._load()

    def _load(self) -> None:
        try:
            if not self.path.exists():
                return
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self.unigrams = {str(k): int(v) for k, v in (data.get("unigrams") or {}).items()}
            self.bigrams = {str(k): int(v) for k, v in (data.get("bigrams") or {}).items()}
        except (OSError, ValueError, TypeError):
            self.unigrams, self.bigrams = {}, {}

    def _save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(
                json.dumps(
                    {"unigrams": self.unigrams, "bigrams": self.bigrams},
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
        except OSError:
            pass

    def observe(self, text: str) -> None:
        """Apprend une phrase validée : comptage de mots et de paires consécutives."""
        words = [ _key(w) for w in tokens(text) ]
        for word in words:
            self.unigrams[word] = self.unigrams.get(word, 0) + 1
        for a, b in zip(words, words[1:]):
            key = f"{a}\t{b}"
            self.bigrams[key] = self.bigrams.get(key, 0) + 1
        self._save()

    def score(self, text: str) -> float:
        """Moyenne des log-probabilités lissées des bigrammes, ramenée dans [0,1]."""
        words = [_key(w) for w in tokens(text)]
        if len(words) < 2:
            return 0.5
        vocab = max(1, len(self.unigrams))
        total = max(1, sum(self.unigrams.values()))
        scores: list[float] = []
        denom = max(0.1, math.log(total + vocab + 1))
        for a, b in zip(words, words[1:]):
            count = self.bigrams.get(f"{a}\t{b}", 0)
            # Lissage additif faible : un bigramme jamais vu doit rester
            # nettement moins probable qu'un bigramme appris.
            prob = (count + 0.1) / (self.unigrams.get(a, 0) + vocab * 1.1)
            scores.append(math.log(prob) / denom)
        return max(0.0, min(1.0, 1.0 + sum(scores) / len(scores)))

    def seed(self, sentences: Iterable[str]) -> None:
        """Initialise le modèle à partir de phrases déjà validées (corrections passées)."""
        for sentence in sentences:
            words = [_key(w) for w in tokens(sentence)]
            for word in words:
                self.unigrams[word] = self.unigrams.get(word, 0) + 1
            for a, b in zip(words, words[1:]):
                key = f"{a}\t{b}"
                self.bigrams[key] = self.bigrams.get(key, 0) + 1
        self._save()
