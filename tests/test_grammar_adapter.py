# -*- coding: utf-8 -*-
"""Contrôle grammatical optionnel (issue #23) : aucun moteur imposé, rien d'appliqué automatiquement."""

from __future__ import annotations

import sys
from types import SimpleNamespace

from phenix_voice.os_control.shadow_buffer import ShadowBuffer, ShadowSegment
from phenix_voice.postprocess.grammar import (
    GrammalecteChecker,
    GrammarIssue,
    NoOpGrammarChecker,
    build_grammar_checker,
)


def test_noop_checker_retourne_toujours_vide():
    assert NoOpGrammarChecker().check("les conversation sont terminée") == []


def test_desactivation_par_variable_denvironnement(monkeypatch):
    monkeypatch.setenv("PHENIX_GRAMMAR", "0")
    assert isinstance(build_grammar_checker(), NoOpGrammarChecker)


def test_dependance_absente_donne_le_checker_inerte(monkeypatch):
    monkeypatch.setitem(sys.modules, "pygrammalecte", None)
    assert isinstance(build_grammar_checker(), NoOpGrammarChecker)


def test_grammalecte_checker_extrait_les_suggestions(monkeypatch):
    message = SimpleNamespace(start=4, end=16, message="Accord", suggestions=["conversations"])
    fake = SimpleNamespace(grammalecte_text=lambda _text: [message])
    monkeypatch.setitem(sys.modules, "pygrammalecte", fake)
    issues = GrammalecteChecker().check("les conversation sont terminée")
    assert issues == [GrammarIssue(4, 16, "Accord", ("conversations",))]


def test_shadow_buffer_recent_context_s_arrete_a_la_phrase_precedente():
    buf = ShadowBuffer()
    buf._segments.extend(
        [
            ShadowSegment("Phrase précédente.", "Phrase précédente.", 2),
            ShadowSegment("Les conversation", "Les conversation", 2),
            ShadowSegment(" sont terminée.", " sont terminée.", 2),
        ]
    )
    assert buf.recent_context() == "Les conversation sont terminée."


def test_shadow_buffer_recent_context_sans_frontiere_prend_tous_les_souffles():
    buf = ShadowBuffer()
    for i in range(8):
        buf._segments.append(ShadowSegment(f"mot{i} ", f"mot{i} ", 1))
    assert buf.recent_context() == "".join(f"mot{i} " for i in range(8))


def test_shadow_buffer_recent_context_plafonne_en_caracteres():
    buf = ShadowBuffer()
    for i in range(30):
        buf._segments.append(ShadowSegment(f"mot{i} ", f"mot{i} ", 1))
    context = buf.recent_context(max_chars=40)
    assert len(context) <= 40
    assert context.startswith("mot")


def test_mot_inconnu_recupere_les_suggestions_orthographiques(monkeypatch):
    msg = SimpleNamespace(
        start=66,
        end=74,
        message="Mot inconnu : plusieur",
        word="plusieur",
        suggestions=[],
    )
    monkeypatch.setitem(
        sys.modules, "pygrammalecte", SimpleNamespace(grammalecte_text=lambda _t: [msg])
    )

    class Speller:
        def suggest(self, word):
            return iter([["plusieurs", "pousseur"]])

    monkeypatch.setitem(
        sys.modules,
        "grammalecte",
        SimpleNamespace(
            GrammarChecker=lambda _lang: SimpleNamespace(getSpellChecker=lambda: Speller())
        ),
    )
    issues = GrammalecteChecker().check("une phrase en plusieur morceaux")
    assert issues[0].suggestions == ("plusieurs", "pousseur")


def test_faux_positif_accord_apres_n_fois_est_filtre(monkeypatch):
    msg = SimpleNamespace(
        start=7,
        end=25,
        message="Accord de nombre erroné avec « sept » : « impossible » devrait être au pluriel.",
        suggestions=["impossibles"],
    )
    monkeypatch.setitem(
        sys.modules, "pygrammalecte", SimpleNamespace(grammalecte_text=lambda _t: [msg])
    )
    assert GrammalecteChecker().check("J'ai sept fois impossible.") == []
