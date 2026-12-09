"""Hypothèses d'homophones issues du dictionnaire phonémique local MFA.

Retour terrain 05/12 : il manque des hypothèses pour les mots qui peuvent
s'écrire de plusieurs façons (« a / à », « ou / où », « son / sont »…). Quand
Whisper choisit la mauvaise graphie, redire dix fois la commande ne suffit pas.

La ressource ``corpus/french_mfa_ext.dict`` (~107 000 entrées, licence du
corpus MFA) contient déjà, pour chaque mot, sa prononciation IPA. On construit
un index ``prononciation → mots`` en mémoire, une seule fois, sans GPU, sans
réseau et sans modèle supplémentaire. Le correctif ne touche jamais le texte
écrit par défaut : il propose seulement des variantes dans la boîte « Corriger
ça » et un repli de recherche pour « Corriger le mot X ».
"""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache
from pathlib import Path

from phenix_voice.postprocess.agreement import load_agreement_lexicon
from phenix_voice.postprocess.lexical_filter import load_personal_vocabulary

_CORPUS_DIR = Path(__file__).resolve().parents[3] / "corpus"
_MFA_PATH = _CORPUS_DIR / "french_mfa_ext.dict"
_OOV_PATH = _CORPUS_DIR / "oov_extra.dict"

_WORD_RE = re.compile(r"[A-Za-zÀ-ÿŒœÆæ]+(?:['’][A-Za-zÀ-ÿŒœÆæ]+)*")

# Paires incontournables : courts, très fréquentes, et parfois absentes du
# dictionnaire MFA sous la forme accentuée retenue par Whisper.
_MINIMAL_PAIRS: dict[str, tuple[str, ...]] = {
    "a": ("à",),
    "à": ("a",),
    "ou": ("où",),
    "où": ("ou",),
    "ce": ("se",),
    "se": ("ce",),
    "son": ("sont",),
    "sont": ("son",),
    "ca": ("ça",),
    "ça": ("ca",),
    "leur": ("leurs",),
    "leurs": ("leur",),
}

_MAX_FAMILY = 8  # au-delà, une même prononciation (/a/) noierait la liste


@lru_cache(maxsize=1)
def load_homophone_index() -> tuple[dict[str, str], dict[str, tuple[str, ...]]]:
    """Construit `(mot → clé phonémique, clé → mots)` depuis les corpus locaux.

    Pour un mot à plusieurs prononciations, on garde la plus probable (1ʳᵉ
    colonne numérique). Les familles sont plafonnées et triées par probabilité
    décroissante pour rester lisibles dans la fenêtre de correction.
    """
    pronunciations: dict[str, tuple[float, str]] = {}
    for path in (_MFA_PATH, _OOV_PATH):
        if not path.exists():
            continue
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for line in lines:
            fields = line.split("\t")
            if len(fields) < 2:
                continue
            word = fields[0].strip().casefold()
            if not word or not _WORD_RE.fullmatch(word):
                continue
            try:
                probability = float(fields[1]) if len(fields) > 2 else 0.5
            except ValueError:
                probability = 0.5
            # Dernier champ = phonèmes séparés par des espaces (format MFA).
            key = " ".join(fields[-1].split())
            if not key:
                continue
            previous = pronunciations.get(word)
            if previous is None or probability > previous[0]:
                pronunciations[word] = (probability, key)

    word_to_key = {word: key for word, (_prob, key) in pronunciations.items()}
    buckets: dict[str, list[tuple[float, str]]] = {}
    for word, (probability, key) in pronunciations.items():
        if len(word) < 2:  # les lettres seules sont gérées par _MINIMAL_PAIRS
            continue
        buckets.setdefault(key, []).append((probability, word))
    families: dict[str, tuple[str, ...]] = {}
    for key, values in buckets.items():
        values.sort(key=lambda item: (-item[0], item[1]))
        families[key] = tuple(word for _prob, word in values[:_MAX_FAMILY])
    return word_to_key, families


def phone_key(word: str) -> str:
    """Clé phonémique d'un mot, ou chaîne vide si le mot est absent du corpus."""
    if not word:
        return ""
    key, _families = load_homophone_index()
    return key.get(word.strip().casefold(), "")


def are_homophones(first: str, second: str) -> bool:
    """Vrai si deux mots distincts se prononcent identiquement selon le corpus."""
    a, b = (first or "").strip().casefold(), (second or "").strip().casefold()
    if not a or not b or a == b:
        return False
    if b in _MINIMAL_PAIRS.get(a, ()):
        return True
    key_a, key_b = phone_key(a), phone_key(b)
    return bool(key_a and key_a == key_b)


def rough_phone_key(word: str) -> str:
    """Clé phonétique approximative pour un mot ABSENT du dictionnaire MFA.

    Whisper écrit parfois une forme qui n'existe pas (« vergule », « vitement ») :
    elle n'a donc aucune clé MFA. Cette clé orthographique permet tout de même
    de la rapprocher de la forme attendue (« virgule ») par distance courte.
    """
    text = unicodedata.normalize("NFKD", (word or "").casefold())
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    replacements = (
        ("ph", "f"),
        ("ch", "sh"),
        ("th", "t"),
        ("eau", "o"),
        ("au", "o"),
        ("ou", "u"),
        ("ei", "e"),
        ("ai", "e"),
        ("eu", "e"),
        ("gn", "gn"),
        ("ss", "s"),
        ("ll", "l"),
    )
    for source, target in replacements:
        text = text.replace(source, target)
    # Consonnes finales le plus souvent muettes en français.
    text = text.rstrip("sxtdp")
    return text


def phonetic_distance(first: str, second: str) -> int:
    """Distance entre deux mots : MFA si disponible, sinon clé approximative."""
    a, b = first.casefold(), second.casefold()
    if not a or not b or a == b:
        return 0 if a == b else 99
    key_a, key_b = phone_key(a), phone_key(b)
    if key_a and key_b:
        return _tokens_distance(key_a.split(), key_b.split())
    return _tokens_distance(rough_phone_key(a).split(), rough_phone_key(b).split())


def _tokens_distance(a: list[str], b: list[str]) -> int:
    """Levenshtein sur de courtes suites de phonèmes ou de syllabes."""
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (ca != cb)))
        previous = current
    return previous[-1]


def similar_sounding(first: str, second: str, max_distance: int = 1) -> bool:
    """Vrai si deux graphies distinctes sont proches à l'oreille ou à l'écrit."""
    a, b = first.casefold(), second.casefold()
    if not a or not b or a == b:
        return False
    if are_homophones(a, b):
        return True
    if len(a) < 4 or len(b) < 4:
        return False
    return phonetic_distance(a, b) <= max_distance


def _form_key(word: str) -> str:
    """Clé de forme : minuscules, sans accents ni espaces."""
    decomposed = unicodedata.normalize("NFKD", (word or "").casefold())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch) and not ch.isspace())


@lru_cache(maxsize=1)
def _known_forms_index() -> dict[str, tuple[str, ...]]:
    """Formes écrites réelles (MFA + Lexique383 + personnel), indexées par clé."""
    words: set[str] = set(load_homophone_index()[0])
    for family in load_agreement_lexicon().values():
        words.update(family)
    index: dict[str, set[str]] = {}
    for word in words:
        key = _form_key(word)
        if len(key) >= 4:
            index.setdefault(key, set()).add(word)
    return {
        key: tuple(sorted(forms, key=lambda form: (len(form), form)))
        for key, forms in index.items()
    }


def closest_known_form(word: str) -> str | None:
    """Forme réelle la plus proche d'un mot inconnu, ou `None` si ambigu.

    Règle générale (aucun cas particulier) : même initiale, longueur ±1,
    distance d'édition ≤ 1, pondérée par la sonorité et l'origine du mot. Une
    marge nette sur le deuxième candidat est exigée.
    """
    key = _form_key(word)
    if len(key) < 4:
        return None
    index = _known_forms_index()
    personal = {word.casefold() for word in load_personal_vocabulary()}
    scored: list[tuple[int, str]] = []
    for other_key, forms in index.items():
        if abs(len(other_key) - len(key)) > 1 or other_key[:1] != key[:1]:
            continue
        distance = _tokens_distance(list(key), list(other_key))
        if distance > 1:
            continue
        for form in forms:
            score = -4 * distance - 2 * phonetic_distance(word, form)
            if form.casefold() in personal:
                score += 2
            scored.append((score, form))
    if not scored:
        return None
    scored.sort(key=lambda item: (-item[0], item[1]))
    if len(scored) > 1 and scored[0][0] - scored[1][0] < 2:
        return None
    return scored[0][1]


def _match_case(variant: str, model: str) -> str:
    """Repose la casse du modèle sur la variante (« À » reste majuscule)."""
    if model.isupper():
        return variant.upper()
    if model[:1].isupper():
        return variant[:1].upper() + variant[1:]
    return variant


def homophone_variants(text: str, max_variants: int = 9, max_per_word: int = 2) -> list[str]:
    """Variantes du texte dicté, une substitution d'un mot par homophone chacune.

    Les mots sont traités depuis la fin (comme les accords) et la liste est
    dédupliquée sans distinction de casse. Le texte d'origine n'est jamais
    retourné : il reste le choix par défaut à la dictée directe.
    """
    _keys, families = load_homophone_index()
    if not text or not text.strip() or max_variants <= 0:
        return []
    out: list[str] = []
    seen: set[str] = {text.casefold()}
    matches = list(reversed(list(_WORD_RE.finditer(text))))

    def emit(match: re.Match[str], candidates: list[str]) -> bool:
        """Ajoute les variantes d'un mot ; retourne True si le quota est atteint."""
        token = match.group(0)
        cut = max(token.rfind("'"), token.rfind("’"))
        prefix, core = (token[: cut + 1], token[cut + 1 :]) if cut >= 0 else ("", token)
        lowered = core.casefold()
        used = 0
        for variant in candidates:
            if variant.casefold() == lowered or variant.casefold() in seen:
                continue
            word = prefix + _match_case(variant, core)
            candidate_text = text[: match.start()] + word + text[match.end() :]
            key = candidate_text.casefold()
            if key in seen:
                continue
            seen.add(key)
            out.append(candidate_text)
            used += 1
            if used >= max_per_word or len(out) >= max_variants:
                return True
        return False

    # Passe 1 : paires incontournables (a/à, son/sont…) pour TOUS les mots.
    # Passe 2 : familles phonémiques complètes. Sans cela, un mot comme « ami »
    # (qui a des variantes d'accord) épuiserait le quota avant « son ».
    for match in matches:
        if emit(match, list(_MINIMAL_PAIRS.get(match.group(0).casefold(), ()))):
            return out
    # Passe 2 : mots inconnus du MFA (« vergule ») — prioritaire sur les
    # familles génériques, sinon un mot comme « moi » épuise le quota.
    for match in matches:
        token = match.group(0)
        if len(token) < 4 or phone_key(token):
            continue
        replacement = closest_known_form(token)
        if replacement is not None and emit(match, [replacement]):
            return out
    for match in matches:
        token = match.group(0)
        lowered = token.casefold()
        # Les familles MFA contiennent des emprunts (« songs » pour /sɔ̃/).
        # On garde seulement des graphies de longueur proche : l'accord est
        # déjà couvert par Lexique383, les paires courtes par _MINIMAL_PAIRS.
        family = [
            word
            for word in families.get(phone_key(token), ())
            if abs(len(word) - len(lowered)) <= 1
        ]
        if emit(match, family):
            return out
    return out


def merge_homophone_alternatives(
    text: str,
    alternatives: list[str],
    max_total: int = 9,
    max_homophone: int = 2,
) -> list[str]:
    """Hypothèses STT/accords d'abord, puis au plus `max_homophone` homophones."""
    merged: list[str] = []
    seen: set[str] = set()
    chain = list(alternatives or []) + homophone_variants(text, max_variants=max_homophone)
    for alt in chain:
        key = (alt or "").strip().casefold()
        if not key or key in seen:
            continue
        seen.add(key)
        merged.append(alt)
        if len(merged) >= max_total:
            break
    return merged
