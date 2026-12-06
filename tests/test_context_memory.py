# -*- coding: utf-8 -*-
"""Mémoire de contexte inter-souffles (retour terrain 06/12)."""

from phenix_voice.postprocess.coherence import (
    adapt_typography_to_target,
    build_contextual_prompt,
)
from phenix_voice.postprocess.context_memory import ContextMemory


def test_memorise_un_pluriel_sans_appel_systeme():
    """« les chatons » doit donner un indice de pluriel au souffle suivant."""
    memory = ContextMemory()
    memory.observe("les chatons")
    assert memory.plural is True
    assert memory.last_char == "s"
    assert "pluriel" in memory.prompt_hint()


def test_memorise_une_parenthèse_ouvrante():
    """Le caractère précédent évite d'ajouter un espace après « ( »."""
    memory = ContextMemory()
    memory.observe("Suite du texte (")
    assert memory.last_char == "("
    assert "parenthèse" in memory.prompt_hint()
    assert adapt_typography_to_target("mot", memory.preceding_char()) == "mot"


def test_memorise_une_virgule_tapee():
    """Une virgule tapée à la main ne réclame pas d'espace devant."""
    memory = ContextMemory()
    memory.observe("premier point,")
    assert memory.last_char == ","
    assert "pas d'espace" in memory.prompt_hint()
    assert adapt_typography_to_target("deuxième", memory.preceding_char()) == "deuxième"


def test_prompt_inclut_l_indice_sans_changer_le_contexte():
    """L'indice court est ajouté au prompt Whisper, en plus du texte récent."""
    prompt = build_contextual_prompt(
        "prompt", "les chatons", hint="Indice de contexte : chatons ; pluriel."
    )
    assert "Contexte récent : les chatons" in prompt
    assert "pluriel" in prompt
