# -*- coding: utf-8 -*-
"""Issue #27 : registre de commandes paramétrées, indépendant de l'enum fermée."""

from __future__ import annotations

from phenix_voice.postprocess.commands import COMMANDS, match_command


def test_registre_contient_les_trois_verbes_du_prototype():
    assert set(COMMANDS) == {"corriger", "sélectionner", "copier", "restaurer"}
    assert COMMANDS["corriger"].needs_target
    assert not COMMANDS["copier"].needs_target


def test_corriger_avec_occurrence():
    assert match_command("corriger machin occurrence deux") == ("corriger", "machin", 2)


def test_selectionner_tolere_les_accents_et_la_casse():
    assert match_command("SELECTIONNER Reconnaissance") == (
        "sélectionner",
        "reconnaissance",
        0,
    )


def test_copier_sans_cible():
    assert match_command("Copier") == ("copier", "", 0)
    assert match_command("Copier ceci") is None


def test_corriger_ca_reste_une_commande_historique():
    assert match_command("Corriger ça") is None


def test_corriger_le_mot_leve_l_homophonie_ca_chat():
    assert match_command("Corriger le mot chat") == ("corriger", "chat", 0)
    assert match_command("Corriger ça") is None


def test_restaurer_le_profil():
    assert match_command("Restaurer le profil") == ("restaurer", "le profil", 0)
