# -*- coding: utf-8 -*-
"""Tests du décodage contraint au français (prototype 19/12)."""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np

from phenix_voice.stt.french_constraint import (
    FrenchConstraint,
    expand_french_forms,
    is_separator_token,
)


class FakeTokenizer:
    """Tokeniseur minimal : un token par caractère, `Ġ` pour l'espace."""

    def __init__(self) -> None:
        self.vocab: dict[str, int] = {"Ġ": 0}
        for index, character in enumerate("abcdejs.!?"):
            self.vocab[character] = index + 1
        self.vocab["<|endoftext|>"] = 100
        self.reverse = {value: key for key, value in self.vocab.items()}

    def get_vocab(self) -> dict[str, int]:
        return dict(self.vocab)

    def encode(self, text: str, add_special_tokens: bool = False) -> SimpleNamespace:
        ids = [0] if text.startswith(" ") else []
        ids.extend(self.vocab[character] for character in text.strip() if character in self.vocab)
        return SimpleNamespace(ids=ids)

    def decode(self, ids: list[int], skip_special_tokens: bool = True) -> str:
        return "".join(
            " " if self.reverse[token_id] == "Ġ" else self.reverse[token_id]
            for token_id in ids
            if token_id != 100 or not skip_special_tokens
        )


def _constraint(words: tuple[str, ...]) -> FrenchConstraint:
    tokenizer = FakeTokenizer()
    return FrenchConstraint(tokenizer, 100, words)


def test_regular_inflections_cover_real_words_without_inventing() -> None:
    expanded = expand_french_forms({"paramétrer", "fermant"})
    assert "paramétrées" in expanded
    assert "fermante" in expanded
    assert "hypoters" not in expanded


def test_separator_detection() -> None:
    assert is_separator_token("Ġ")
    assert is_separator_token("Ġ,")
    assert not is_separator_token("Ġdivers")
    assert not is_separator_token("abc")


def test_constraint_follows_word_prefix() -> None:
    constraint = _constraint(("abc", "des"))
    tokenizer = constraint.tokenizer
    assert constraint.allowed_tokens([]) is not None
    after_ab = constraint.allowed_tokens(tokenizer.encode("ab").ids)
    assert after_ab is not None
    assert tokenizer.vocab["c"] in after_ab
    assert tokenizer.vocab["e"] not in after_ab


def test_complete_word_can_start_another_one() -> None:
    constraint = _constraint(("abc", "des"))
    tokenizer = constraint.tokenizer
    after_word = constraint.allowed_tokens(tokenizer.encode("abc").ids)
    assert after_word is not None
    assert tokenizer.vocab["!"] in after_word  # ponctuation
    assert 100 in after_word  # fin de transcription
    assert 0 in constraint.word_starts  # token espace = début du mot suivant


def test_unknown_prefix_disables_constraint() -> None:
    constraint = _constraint(("abc",))
    tokenizer = constraint.tokenizer
    assert constraint.allowed_tokens(tokenizer.encode("j").ids) is None


def test_mask_forbids_only_unknown_tokens() -> None:
    constraint = _constraint(("abc",))
    tokenizer = constraint.tokenizer
    logits = np.zeros(101, dtype=np.float64)
    logits[tokenizer.vocab["e"]] = 10.0
    logits[tokenizer.vocab["c"]] = 5.0
    masked = constraint.mask(logits, tokenizer.encode("ab").ids)
    assert masked[tokenizer.vocab["e"]] == -1e9
    assert masked[tokenizer.vocab["c"]] == 5.0
    assert logits[tokenizer.vocab["e"]] == 10.0  # pureté
