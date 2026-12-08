# -*- coding: utf-8 -*-
"""Contrôle grammatical optionnel (issue #23) : aucun moteur imposé, rien d'appliqué automatiquement."""

from __future__ import annotations

import sys
from types import SimpleNamespace

import numpy as np

from phenix_voice.main import PhenixVoiceController
from phenix_voice.os_control.shadow_buffer import ShadowBuffer, ShadowSegment
from phenix_voice.services.correction import _grammar_key, _tail_replacement
from phenix_voice.postprocess.grammar import (
    GrammalecteChecker,
    GrammarIssue,
    NoOpGrammarChecker,
    build_grammar_checker,
)
from phenix_voice.ui.hud import MicState


def test_noop_checker_retourne_toujours_vide():
    assert NoOpGrammarChecker().check("les conversation sont terminée") == []
    assert NoOpGrammarChecker().is_valid("nimportequoi") is True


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


class FakeBuffer(ShadowBuffer):
    """Buffer sans Win32 : on capture les effacements/injections."""

    def __init__(self):
        super().__init__()
        self.sent: list[tuple] = []

    def _send_backspaces(self, count):
        self.sent.append(("bs", count))
        return {"events_requested": count}

    def _send_text(self, text):
        self.sent.append(("text", text))
        return len(text), {"send_ok": True}


def test_replace_last_n_efface_les_souffles_et_reinjecte():
    buf = FakeBuffer()
    for i, size in enumerate((5, 7, 3)):
        buf._segments.append(
            ShadowSegment(f"mot{i} ", f"mot{i} ", size, audio_pcm=np.ones(16, dtype=np.float32))
        )
    old, new = buf.replace_last_n("mot0 phrase corrigée", 2)
    assert len(old) == 2
    assert ("bs", 10) in buf.sent
    assert ("text", "mot0 phrase corrigée") in buf.sent
    assert new is not None and len(new.audio_pcm) == 32
    assert buf.last_segment is new


def test_current_sentence_retourne_les_segments_de_la_phrase():
    buf = ShadowBuffer()
    buf._segments.extend(
        [
            ShadowSegment("Phrase précédente.", "Phrase précédente.", 2),
            ShadowSegment("Les conversation", "Les conversation", 2, audio_pcm=np.ones(4)),
            ShadowSegment(" sont terminée.", " sont terminée.", 2, audio_pcm=np.ones(4)),
        ]
    )
    text, segments = buf.current_sentence()
    assert text == "Les conversation sont terminée."
    assert len(segments) == 2


def test_effacement_utilise_la_longueur_reelle_et_journalise_l_ecart():
    buf = FakeBuffer()
    # Ancien segment dont le compteur mémorisé est faux d'un caractère.
    buf._segments.append(ShadowSegment(" bonjour", "bonjour", 7))
    logs: list[tuple] = []
    buf._action_logger = lambda action, **kw: logs.append((action, kw))
    buf.replace_last_n(" bonjour le monde", 1)
    assert ("bs", 8) in buf.sent
    assert any(
        a == "backspace_count_mismatch" and d["stored"] == 7 and d["actual"] == 8 for a, d in logs
    )


def test_application_de_la_correction_grammaticale_est_journalisee(monkeypatch):
    logs: list[tuple] = []
    transcript: list[tuple] = []
    monkeypatch.setattr("phenix_voice.services.correction.QTimer.singleShot", lambda _ms, _cb: None)
    ctrl = SimpleNamespace(
        hud=SimpleNamespace(
            set_transcript=lambda *a: transcript.append(a),
            set_correction_edit_text=lambda *_a, **_k: None,
            set_grammar_enabled=lambda *_a: None,
        ),
        injection_logger=SimpleNamespace(log_action=lambda action, **kw: logs.append((action, kw))),
        _pending_correction_text="ancien texte",
        _remember_correction_target=lambda: None,
        open_correction_for_last=lambda: None,
    )
    PhenixVoiceController.apply_grammar_replacement(ctrl, "phrase corrigée", 2)
    assert logs[0][0] == "grammar_proposed"
    assert logs[0][1]["count"] == 2
    assert ctrl._pending_correction_text == "phrase corrigée"
    assert ctrl._pending_correction_count == 2
    assert transcript


def test_validation_conserved_le_nombre_de_souffles_proposes():
    """Une suggestion grammaticale sur 3 souffles reste sur 3 après validation."""
    calls = []
    ctrl = SimpleNamespace(
        _learn_on_correction=True,
        _pending_correction_count=3,
        _perform_replacement=lambda text, learn, count=1: calls.append((text, learn, count)),
        _consume_pending_count=lambda: PhenixVoiceController._consume_pending_count(ctrl),
        _observe_validated=lambda _text: None,
        _refresh_correction_after_apply=lambda: None,
    )
    PhenixVoiceController.apply_manual_correction(ctrl, "  phrase corrigée  ")
    assert calls == [("phrase corrigée", True, 3)]
    assert ctrl._pending_correction_count == 1


def test_manual_correction_est_appliquee_puis_grammaire_recalculee(monkeypatch):
    """Choix utilisateur 02/12 : on applique la saisie, puis on recalcule les suggestions."""
    scheduled: list[tuple] = []
    monkeypatch.setattr(
        "phenix_voice.services.correction.QTimer.singleShot",
        lambda ms, cb: scheduled.append((ms, cb)),
    )
    performed: list[tuple] = []
    ctrl = SimpleNamespace(
        _learn_on_correction=True,
        _pending_correction_text="",
        _perform_replacement=lambda text, learn, count=1: performed.append((text, learn)),
        open_correction_for_last=lambda: None,
        _observe_validated=lambda _t: None,
        shadow_buffer=SimpleNamespace(current_sentence=lambda: ("texte corrigé", [])),
        grammar_checker=SimpleNamespace(check=lambda _text: []),
    )
    ctrl._refresh_correction_after_apply = (
        lambda: PhenixVoiceController._refresh_correction_after_apply(ctrl)
    )
    PhenixVoiceController.apply_manual_correction(ctrl, "  correction écrite  ")
    assert performed == [("correction écrite", True)]
    assert ctrl._pending_correction_text == "correction écrite"
    assert scheduled == []  # aucun correctif grammatical -> pas de réouverture


def test_mot_personnel_n_est_pas_corrige_par_la_grammaire():
    """« Whisper » est dans le vocabulaire technique : Grammalecte doit se taire."""
    issue = GrammarIssue(start=0, end=7, message="Orthographe", suggestions=("Whis per",))
    ctrl = SimpleNamespace(
        shadow_buffer=SimpleNamespace(
            current_sentence=lambda: (
                "Whisper est local",
                [SimpleNamespace(injected_text="Whisper est local")],
            )
        ),
        grammar_checker=SimpleNamespace(check=lambda _text: [issue]),
        _rejected_grammar=set(),
    )
    assert PhenixVoiceController._grammar_fixes(ctrl) == []


def test_correctif_grammatical_refuse_n_est_plus_propose():
    """Le bouton « Refuser » mémorise la paire pour ne pas rouvrir la fenêtre."""
    issue = GrammarIssue(start=12, end=19, message="Accord", suggestions=("trouvé",))
    ctrl = SimpleNamespace(
        shadow_buffer=SimpleNamespace(
            current_sentence=lambda: (
                "je n'ai pas trouvez",
                [SimpleNamespace(injected_text="je n'ai pas trouvez")],
            )
        ),
        grammar_checker=SimpleNamespace(check=lambda _text: [issue]),
        _rejected_grammar={_grammar_key("trouvez", "trouvé")},
    )
    assert PhenixVoiceController._grammar_fixes(ctrl) == []


def test_correctif_grammatical_limite_au_dernier_souffle():
    """Une faute dans le dernier souffle ne réécrit pas toute la phrase."""
    issue = GrammarIssue(start=18, end=25, message="Accord", suggestions=("trouvé",))
    segments = [
        SimpleNamespace(injected_text=" Déjà "),
        SimpleNamespace(injected_text="je n'ai pas trouvez"),
    ]
    ctrl = SimpleNamespace(
        shadow_buffer=SimpleNamespace(
            current_sentence=lambda: (" Déjà je n'ai pas trouvez", segments)
        ),
        grammar_checker=SimpleNamespace(check=lambda _text: [issue]),
        _rejected_grammar=set(),
    )
    fixes = PhenixVoiceController._grammar_fixes(ctrl)
    assert len(fixes) == 1
    assert fixes[0][1] == "je n'ai pas trouvé"
    assert fixes[0][2] == 1


def test_reouverture_uniquement_s_il_reste_un_correctif(monkeypatch):
    scheduled: list[tuple] = []
    monkeypatch.setattr(
        "phenix_voice.services.correction.QTimer.singleShot",
        lambda ms, cb: scheduled.append((ms, cb)),
    )
    issue = SimpleNamespace(suggestions=("plusieurs",))
    ctrl = SimpleNamespace(
        shadow_buffer=SimpleNamespace(current_sentence=lambda: ("en plusieur morceaux", [])),
        grammar_checker=SimpleNamespace(check=lambda _text: [issue]),
        open_correction_for_last=lambda: None,
        _observe_validated=lambda _t: None,
    )
    PhenixVoiceController._refresh_correction_after_apply(ctrl)
    assert scheduled and scheduled[0][0] == 0


def test_forme_orale_apprend_aussi_la_regle_mot_a_mot():
    """Issue #5 : `learn_word_mapping` n'était jamais appelé."""
    learned: list[tuple] = []
    reloaded: list[bool] = []
    ctrl = SimpleNamespace(
        shadow_buffer=SimpleNamespace(last_segment=ShadowSegment("bergune", "bergune", 1)),
        processor=SimpleNamespace(
            spoken_forms=SimpleNamespace(
                add=lambda _h, _w: True, last_recorded=("bergune", "berghine")
            ),
            rule_engine=SimpleNamespace(
                learn_word_mapping=lambda h, w: learned.append((h, w)) or True
            ),
        ),
        arbitrator=SimpleNamespace(reload=lambda: reloaded.append(True)),
        hud=SimpleNamespace(set_transcript=lambda *_a: None),
        injection_logger=SimpleNamespace(log_action=lambda *_a, **_k: None),
    )
    PhenixVoiceController.add_spoken_form_from_correction(ctrl, "berghine")
    assert learned == [("bergune", "berghine")]
    assert reloaded == [True]


def test_restoration_du_profil_est_journalisee():
    restored: list[str] = []
    logs: list[tuple] = []
    info = SimpleNamespace(name="avant_correction")
    ctrl = SimpleNamespace(
        snapshot_manager=SimpleNamespace(
            list_snapshots=lambda: [info],
            restore_snapshot=lambda name: restored.append(name) or True,
        ),
        hud=SimpleNamespace(set_transcript=lambda *_a: None),
        injection_logger=SimpleNamespace(log_action=lambda action, **kw: logs.append((action, kw))),
    )
    PhenixVoiceController.restore_profile_snapshot(ctrl, "le profil")
    assert restored == ["avant_correction"]
    assert logs[0][0] == "profile_restored" and logs[0][1]["ok"] is True


def test_identification_fenetre_sans_appel_qt_depuis_le_thread_stt(monkeypatch):
    """RACINE 06/12 : `winId()` cross-thread bloquait « Corriger ça »."""

    def forbidden_win_id():
        raise AssertionError("winId ne doit jamais etre appele depuis le STT")

    def forbidden_foreground():
        raise AssertionError("GetForegroundWindow ne doit jamais etre appele depuis le STT")

    monkeypatch.setattr(
        "phenix_voice.services.correction.user32.GetForegroundWindow", forbidden_foreground
    )
    ctrl = SimpleNamespace(
        _own_hwnds=frozenset({111}),
        _foreground_hwnd=222,
        _correction_target_hwnd=0,
        hud=SimpleNamespace(winId=forbidden_win_id),
        _is_own_window=lambda hwnd: PhenixVoiceController._is_own_window(ctrl, hwnd),
    )
    assert PhenixVoiceController._is_own_window(ctrl, 111) is True
    assert PhenixVoiceController._is_own_window(ctrl, 222) is False
    PhenixVoiceController._remember_correction_target(ctrl)
    assert ctrl._correction_target_hwnd == 222


def test_cache_fenetres_alimente_depuis_le_thread_gui(monkeypatch):
    """Le watchdog GUI remplit le cache ; le STT ne fait que le lire."""
    monkeypatch.setattr("phenix_voice.services.correction.user32.GetForegroundWindow", lambda: 456)
    monkeypatch.setattr(
        "phenix_voice.services.correction.user32.GetWindowTextW",
        lambda hwnd, buf, size: setattr(buf, "value", "OpenCode") or True,
    )
    foreground = []
    ctrl = SimpleNamespace(
        hud=SimpleNamespace(own_hwnds=lambda: frozenset({111})),
        injection_logger=SimpleNamespace(
            set_foreground=lambda hwnd, title: foreground.append((hwnd, title)),
            log_action=lambda *_a, **_k: None,
        ),
        _is_own_window=lambda hwnd: PhenixVoiceController._is_own_window(ctrl, hwnd),
    )
    PhenixVoiceController._refresh_window_cache(ctrl)
    assert ctrl._own_hwnds == frozenset({111})
    assert ctrl._foreground_hwnd == 456
    assert ctrl._foreground_title == "OpenCode"
    assert foreground == [(456, "OpenCode")]


def test_modele_local_ignore_les_validations_par_defaut(monkeypatch):
    """08/12 : plus aucune correction validée avec l'ancien système dans le modèle."""
    monkeypatch.delenv("PHENIX_USE_VALIDATED_CORRECTIONS", raising=False)
    observed = []
    ctrl = SimpleNamespace(
        language_model=SimpleNamespace(observe=lambda text: observed.append(text))
    )
    PhenixVoiceController._observe_validated(ctrl, "texte validé")
    assert observed == []
    monkeypatch.setenv("PHENIX_USE_VALIDATED_CORRECTIONS", "1")
    PhenixVoiceController._observe_validated(ctrl, "texte validé")
    assert observed == ["texte validé"]


def test_etat_du_temoin_revient_en_ecoute_a_l_ouverture():
    """06/12 : la fenêtre ouverte par clic laissait le témoin sur transcription GPU."""
    states = []
    ctrl = SimpleNamespace(
        is_muted=False,
        is_sleeping=False,
        hud=SimpleNamespace(set_state=lambda state: states.append(state)),
    )
    PhenixVoiceController._restore_listening_state(ctrl)
    assert states == [MicState.LISTENING]
    ctrl.is_muted = True
    PhenixVoiceController._restore_listening_state(ctrl)
    assert len(states) == 1  # micro coupé : on ne force pas l'écoute


def test_remplacement_ne_cree_pas_de_double_message():
    """06/12 : effacer 1 souffle mais injecter toute la phrase dupliquait le début."""
    segments = [
        SimpleNamespace(injected_text="Premier souffle "),
        SimpleNamespace(injected_text="deuxième souffle"),
        SimpleNamespace(injected_text=" troisième"),
    ]
    count, prefix, suffix = _tail_replacement(segments, 0, 7, "Premier")
    assert count == 3
    assert prefix == ""
    assert suffix == " souffle deuxième souffle troisième"


def test_grammaire_ne_reecrit_pas_les_souffles_intacts():
    """Une suggestion sur le 1er souffle ne doit pas effacer le reste du message."""
    tail = "car j'ai continué"
    segments = [
        SimpleNamespace(injected_text=tail[:3]),
        SimpleNamespace(injected_text=tail[3:]),
    ]
    fix = GrammarIssue(start=0, end=3, message="Virgule", suggestions=(", car",))
    ctrl = SimpleNamespace(
        shadow_buffer=SimpleNamespace(current_sentence=lambda: (tail, segments)),
        grammar_checker=SimpleNamespace(check=lambda _text: [fix]),
        _rejected_grammar=set(),
    )
    fixes = PhenixVoiceController._grammar_fixes(ctrl)
    assert len(fixes) == 1
    assert fixes[0][2] == 2
    assert fixes[0][1] == ", car j'ai continué"


def test_perform_replacement_injecte_exactement_les_souffles_effaces():
    """Garde-fou anti-duplication : texte injecté == souffles effacés corrigés."""
    calls = []
    segments = [
        SimpleNamespace(injected_text="AAA "),
        SimpleNamespace(injected_text="BBB "),
        SimpleNamespace(injected_text="CCC"),
    ]
    ctrl = SimpleNamespace(
        shadow_buffer=SimpleNamespace(
            current_sentence=lambda: ("AAA BBB CCC", segments),
            replace_last_n=lambda text, count, discard_audio=False: calls.append((text, count)),
        ),
        target_reader=SimpleNamespace(find=lambda _text: []),
        _bind_reader_target=lambda: None,
        _restore_correction_target_focus=lambda: None,
        _restore_listening_state=lambda: None,
        _remember_context=lambda _text: None,
        _shadow_correction=None,
        _uia_correction_span=None,
        _correction_open=True,
        _learn_on_correction=True,
        hud=SimpleNamespace(
            show_correction_panel=lambda *_a, **_k: None,
            set_transcript=lambda *_a: None,
            hide_correction_panel=lambda: None,
            hide_symbol_choice=lambda: None,
        ),
        injection_logger=SimpleNamespace(log_action=lambda *_a, **_k: None),
        _close_correction_bar=lambda: None,
    )
    PhenixVoiceController.correct_target(ctrl, "AAA", 0)
    PhenixVoiceController._perform_replacement(ctrl, "AAA!", True)
    assert calls == [("AAA! BBB CCC", 3)]


def test_corriger_x_replie_sur_le_texte_dicté():
    shown: list[tuple] = []
    ctrl = SimpleNamespace(
        target_reader=SimpleNamespace(find=lambda _t: [], target_hwnd=0),
        shadow_buffer=SimpleNamespace(
            current_sentence=lambda: (
                "Je vais tester",
                [
                    SimpleNamespace(injected_text="Je vais "),
                    SimpleNamespace(injected_text="tester"),
                ],
            )
        ),
        _learn_on_correction=True,
        hud=SimpleNamespace(
            show_correction_panel=lambda *a, **k: shown.append(a),
            set_transcript=lambda *_a: None,
        ),
        injection_logger=SimpleNamespace(log_action=lambda *_a, **_k: None),
    )
    ctrl._bind_reader_target = lambda: None
    PhenixVoiceController.correct_target(ctrl, "tester", 0)
    assert shown and shown[0][0] == "tester"
    assert ctrl._shadow_correction[0] == 1


def test_corriger_x_trouve_un_homophone_du_texte_dicté():
    """« Corriger son » doit trouver « sont » même si l'orthographe diffère."""
    shown: list[tuple] = []
    logs: list[tuple] = []
    ctrl = SimpleNamespace(
        target_reader=SimpleNamespace(find=lambda _t: [], target_hwnd=0),
        shadow_buffer=SimpleNamespace(
            current_sentence=lambda: (
                "je suis sont ami",
                [SimpleNamespace(injected_text="je suis sont ami")],
            )
        ),
        _learn_on_correction=True,
        hud=SimpleNamespace(
            show_correction_panel=lambda *a, **k: shown.append(a),
            set_transcript=lambda *_a: None,
        ),
        injection_logger=SimpleNamespace(log_action=lambda action, **kw: logs.append((action, kw))),
    )
    ctrl._bind_reader_target = lambda: None
    ctrl._restore_correction_target_focus = lambda: None
    PhenixVoiceController.correct_target(ctrl, "son", 0)
    assert shown and shown[0][0] == "sont"
    assert any(
        action == "correction_target_found" and kw.get("source") == "shadow-phonetic"
        for action, kw in logs
    )


def test_boutons_grammaire_desactives_tant_que_la_saisie_n_est_pas_validee():
    enabled: list[bool] = []
    ctrl = SimpleNamespace(
        _correction_open=True,
        _spelling_mode=False,
        _pending_correction_text="",
        shadow_buffer=SimpleNamespace(last_segment=SimpleNamespace(injected_text="texte initial")),
        hud=SimpleNamespace(
            set_grammar_enabled=enabled.append,
            set_spelling_text=lambda *_a: None,
        ),
    )
    PhenixVoiceController.set_pending_correction_text(ctrl, "texte corrige")
    assert enabled == [False]
