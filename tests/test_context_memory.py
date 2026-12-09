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


def test_pluriels_irreguliers_sont_reconnus():
    """-s n'est pas la seule marque du pluriel en français."""
    for text in ("chevaux", "eaux", "animaux", "bijoux", "journaux", "petites", "tables"):
        memory = ContextMemory()
        memory.observe(text)
        assert memory.plural is True, text
    memory.observe("texte")
    assert memory.plural is False


def test_indices_structures_pour_le_classement():
    """Les indices servent aussi au score des hypothèses, pas seulement au prompt."""
    memory = ContextMemory()
    memory.observe("les chevaux")
    features = memory.features()
    assert features["plural"] is True
    assert features["last_char"] == "x"
    assert features["sentence_start"] is False


def test_pluriels_irreguliers_sans_dictionnaire_mfa(monkeypatch, tmp_path):
    """CI : le dictionnaire MFA dérivé est ignoré par Git, il ne doit pas manquer."""
    import phenix_voice.postprocess.context_memory as memory_module
    import phenix_voice.postprocess.homophones as homophone_module

    monkeypatch.setattr(homophone_module, "_MFA_PATH", tmp_path / "absent.dict")
    homophone_module.load_homophone_index.cache_clear()
    memory_module._known_plural_forms.cache_clear()
    memory = memory_module.ContextMemory()
    memory.observe("chevaux et eaux")
    assert memory.plural is True


def test_casse_et_contextes_specialux():
    """Majuscule après point, acronyme, adresse, nombre, trait d'union."""
    memory = ContextMemory()
    memory.observe("Bonjour.")
    assert memory.sentence_start is True
    assert "majuscule" in memory.prompt_hint()
    memory.observe("l'")
    assert "élision" in memory.prompt_hint()
    memory.observe("adresse@example.com")
    assert memory.special == "email/url"
    memory.observe("version 2")
    assert memory.special == "number"
    memory.observe("petit-fils")
    assert memory.special == "mot composé"


def test_regles_typographiques_francaises():
    """Signes doubles, guillemets, @, %, unités et ordinaux (sources 06/12)."""
    from phenix_voice.postprocess.french_typography import (
        rule_after_char,
        rule_before_token,
    )

    assert "pas d'espace" in rule_after_char("@")
    assert "insécable" in rule_before_token("%")
    assert "guillemet" in rule_before_token("« citation")
    assert "ordinal" in rule_before_token("1er")
    memory = ContextMemory()
    memory.observe("Attention !")
    assert "espace après" in memory.space_rule
    memory.observe("Il fait 20 °C")
    assert memory.special != "number" or "espace" in memory.space_rule
    assert memory.prompt_hint().startswith(" Indice de contexte")


def test_genre_feminin_et_masculin():
    """Les déterminants donnent un indice de genre, pas seulement la terminaison."""
    memory = ContextMemory()
    memory.observe("la table")
    assert memory.feminine is True
    memory.observe("le chaton")
    assert memory.feminine is False


def test_prompt_inclut_l_indice_sans_changer_le_contexte():
    """L'indice court est ajouté au prompt Whisper, en plus du texte récent."""
    prompt = build_contextual_prompt(
        "prompt", "les chatons", hint="Indice de contexte : chatons ; pluriel."
    )
    assert "Contexte récent : les chatons" in prompt
    assert "pluriel" in prompt
