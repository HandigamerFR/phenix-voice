"""Couche de cohérence inter-souffles (étape 1 du plan de cohérence validé le 13/11).

Sous-ensemble minimal implémenté maintenant :
- `strip_auto_punctuation` : retire TOUTE la ponctuation/symbole auto-ajouté par le
  modèle de transcription. Le pipeline ne produit plus aucune ponctuation
  automatique : seules les formes dictées explicitement (« virgule », « point »,
  « arobase »…) sont écrites. La couche de cohérence remettra une ponctuation
  ultérieure selon des options choisies par l'utilisateur.
- `adapt_chunk_to_context` : casse et espacement cohérents avec le souffle
  précédent (majuscule uniquement au début du texte et après une fin de phrase
  dictée ; minuscule sinon ; espace de liaison seulement quand il manque).
- `is_textual_only_correction` : classe une correction en « règle de texte »
  (ponctuation/casse/espace uniquement) vs « erreur acoustique ». Les
  corrections de texte n'alimentent PAS l'apprentissage audio (pas de WAV/LoRA).
"""

from __future__ import annotations

import re

# Caractères de ponctuation/symboles susceptibles d'être auto-ajoutés par le modèle.
# ON NE TOUCHE PAS aux apostrophes (« c'est »), aux traits d'union (« vas-tu »),
# ni aux lettres/chiffres : le texte dicté reste naturel en français.
# La ponctuation dictée (« virgule »…) est produite APRÈS ce nettoyage, elle survit.
_AUTO_PUNCT_CHARS = '.,;:!?«»"“”…()[]{}<>/\\|@#$%^&*=~`_—–'
_AUTO_PUNCT_TABLE = {ord(ch): None for ch in _AUTO_PUNCT_CHARS}

# Séparateurs entre deux chiffres : décimales (« 3,5 » / « 3.5 »), heures
# (« 14:30 ») et dates (« 13/11/2026 ») — contenu dicté, pas de la ponctuation.
_NUMERIC_SEP_RE = re.compile(r"(?<=\d)[.,:/](?=\d)")

# Fins de phrase dictées après lesquelles une majuscule est justifiée.
_SENTENCE_END_CHARS = frozenset(".!?…")

_OPENING_BRACKETS = "([{"
_CLOSING_BRACKETS = ")]}»"

# Signes qui ne tolèrent jamais d'espace devant (typographie française).
NO_SPACE_BEFORE = frozenset(".,;:!?)]}»…«'\"")

# Signes doubles français : espace insécable AVANT, espace ordinaire après.
_DOUBLE_SIGNS = frozenset(";:!?")
# Symboles précédés d'une espace insécable (pourcentage, monnaies).
_NBSP_SYMBOLS = frozenset("%€$£")


def adapt_typography_to_target(text: str, preceding_char: str | None) -> str:
    """Ajuste l'espace avant un souffle d'après le **caractère réel** du document cible.

    Le contexte dicté (`adapt_chunk_to_context`) ne voit pas ce que l'utilisateur
    a tapé : avec UI Automation on sait enfin ce qui précède le curseur (issue #25).
    La fonction ne touche jamais au contenu, seulement à l'espace de liaison.
    """
    if not text:
        return text
    before = preceding_char or ""
    starts_with_space = text[0] in " \t\n"
    first = text[0]
    # Typographie française (sources 06/12) : espace insécable devant les
    # signes doubles et les symboles monétaires/%, espace à l'intérieur des
    # guillemets. On n'ajoute jamais d'espace devant un signe simple.
    if before and (before.isalnum() or before in _CLOSING_BRACKETS):
        if first in _DOUBLE_SIGNS or (first in _NBSP_SYMBOLS and before.isdigit()):
            return "\u00a0" + text.lstrip(" \t")
        if first == "«":
            return " " + text.lstrip(" \t")
        if first == "»":
            return "\u00a0" + text.lstrip(" \t")
    if first == "»" and before and not before.isspace():
        return "\u00a0" + text.lstrip(" \t")
    if first in NO_SPACE_BEFORE:
        # Virgule, point, parenthèse fermante… : jamais d'espace ajouté.
        return text.lstrip(" \t") if starts_with_space else text
    needs_space = False
    if first in _OPENING_BRACKETS:
        # « mot (… » : espace avant une parenthèse ouvrante après un mot.
        needs_space = bool(before) and (before.isalnum() or before in _CLOSING_BRACKETS)
    elif before and before in _CLOSING_BRACKETS and first.isalnum():
        needs_space = True
    elif first == "-" and len(text) > 1 and text[1].isalnum() and before.isalnum():
        # Trait d'union dans un mot composé : on ne sépare pas « petit-fils ».
        return text.lstrip(" \t") if starts_with_space else text
    if not needs_space or starts_with_space or not before or before.isspace():
        return text
    return " " + text


def _clip_tail(text: str, limit: int) -> str:
    """Garde les `limit` derniers caractères, sans couper un mot au début."""
    if limit <= 0:
        return ""
    if len(text) <= limit:
        return text
    clipped = text[-limit:]
    first_space = clipped.find(" ")
    return clipped[first_space + 1 :] if first_space != -1 else clipped


def build_contextual_prompt(
    base: str | None,
    recent_text: str,
    max_chars: int = 400,
    target_text: str | None = None,
    hint: str = "",
) -> str | None:
    """Compose l'`initial_prompt` Whisper avec le contexte récent ET le texte cible lu par UIA.

    `base` (prompt lexical statique fourni en CLI) est conservé en tête. Les deux
    contextes sont normalisés et tronqués dans le même budget pour ne pas alourdir
    le décodeur. Le texte cible est ce qui donne à Whisper le vrai contexte de
    phrase (ex. « une » lu dans le document → « pensée » écrit correctement).
    `hint` est un indice court calculé en RAM par `ContextMemory` (pluriel,
    caractère précédent) — jamais une nouvelle lecture de l'écran.
    """
    recent = _clip_tail(" ".join((recent_text or "").split()), max_chars)
    target = _clip_tail(" ".join((target_text or "").split()), max(0, max_chars - len(recent) - 1))
    parts: list[str] = []
    if recent:
        parts.append(f"Contexte récent : {recent}")
    if target:
        parts.append(f"Texte cible : {target}")
    if hint:
        parts.append(hint.strip())
    if not parts:
        return base or None
    if not base or not base.strip():
        return "\n".join(parts)
    return f"{base.strip()}\n" + "\n".join(parts)


# Comparaison « règles de texte » : ponctuation et espaces ignorés, casse
# ignorée, mais ACCENTS SIGNIFICATIFS (« été » ≠ « et »).
_NON_WORD_RE = re.compile(r"[\W_]+")


def strip_auto_punctuation(text: str) -> str:
    """Retire toute la ponctuation/symbole auto-ajouté par le modèle de transcription.

    Les séparateurs entre chiffres (« 3,5 », « 14:30 », « 13/11/2026 ») sont
    protégés, les apostrophes et traits d'union conservés.
    """
    if not text:
        return text

    protected: list[str] = []

    def _protect(match: re.Match[str]) -> str:
        """Met un séparateur numérique en réserve derrière un marqueur \x01…\x02."""
        protected.append(match.group(0))
        return f"\x01{len(protected) - 1}\x02"

    # 1) séparateurs numériques réservés, 2) ponctuation retirée,
    # 3) réserve réinjectée (les marqueurs ne sont pas dans la table).
    out = _NUMERIC_SEP_RE.sub(_protect, text)
    out = out.translate(_AUTO_PUNCT_TABLE)
    if protected:
        out = re.sub(
            r"\x01(\d+)\x02",
            lambda m: protected[int(m.group(1))],
            out,
        )
    # Nettoyage des espaces résiduels (« mot.  Nouveau » → « mot Nouveau »)
    out = re.sub(r"[ \t]{2,}", " ", out)
    return out.lstrip(" \t").rstrip(" \t")


def _prev_tail(previous_text: str | None) -> str:
    """Fin du texte précédent, hors espaces horizontaux de fin de ligne."""
    return (previous_text or "").rstrip(" \t")


def _starts_new_sentence(previous_text: str | None) -> bool:
    """Vrai au début du texte, après un saut de ligne ou après une fin de phrase dictée."""
    tail = _prev_tail(previous_text)
    if not tail:
        return True
    if tail.endswith("\n"):
        return True
    return tail[-1] in _SENTENCE_END_CHARS


# Mots que le STT peut légitimement écrire en majuscules : on ne les normalise pas.
_KNOWN_ACRONYMS = frozenset(
    {
        "amd",
        "nvidia",
        "otan",
        "gpu",
        "cpu",
        "vram",
        "directml",
        "onnx",
        "windows",
        "lora",
        "mfa",
        "uia",
        "ui",
        "phénix",
        "phenix",
        "ia",
        "rtx",
    }
)
_WORD_TOKENS = re.compile(r"[A-Za-zÀ-ÿŒœÆæ]+(?:['’][A-Za-zÀ-ÿŒœÆæ]+)*")


def _normalize_shouted_words(text: str) -> str:
    """Ramène les mots criés par le STT (« FISQUE QUAND ») en minuscules.

    Les acronymes connus (AMD, NVIDIA, OTAN…) et les noms propres déjà en casse
    normale sont préservés : c'est la casse voulue, pas un artefact du décodage.
    """

    def repl(match: re.Match[str]) -> str:
        word = match.group(0)
        # Seuls les mots ENTIÈREMENT majuscules sont des cris du STT.
        if not word.isupper():
            return word
        if len(word) >= 2 and word.casefold() in _KNOWN_ACRONYMS:
            return word
        return word.lower()

    return _WORD_TOKENS.sub(repl, text)


def adapt_chunk_to_context(text: str, previous_text: str | None) -> str:
    """Harmonise un souffle dicté avec le texte déjà injecté.

    - Casse : majuscule seulement au début du texte et après « . ! ? … » ou un
      saut de ligne ; minuscule sinon (fin du « chaque souffle commence par une
      majuscule automatique »).
    - Espace de liaison : un seul espace manquant est ajouté (corrige le
      « mot.Nouveau » d'après un « point » dicté), inutile sinon.
    """
    if not text:
        return text
    # Un souffle entièrement en majuscules est un artefact du STT, pas une
    # demande de casse : on normalise AVANT de replacer la majuscule initiale.
    text = _normalize_shouted_words(text)
    prev = previous_text or ""
    tail = _prev_tail(prev)

    # 1. Casse du premier caractère alphabétique
    first = text[0]
    if first.isalpha():
        if _starts_new_sentence(prev):
            text = first.upper() + text[1:]
        else:
            text = first.lower() + text[1:]

    # 2. Espace de liaison avec le souffle précédent
    needs_space = (
        bool(tail)
        and not tail.endswith("\n")
        and not prev.endswith((" ", "\t"))
        and tail[-1] not in _OPENING_BRACKETS  # pas d'espace après « ( »
        and text[0] not in "\n "
        and text[0] not in NO_SPACE_BEFORE
    )
    if needs_space:
        text = " " + text
    return text


def _comparison_key(text: str) -> str:
    """Clé de comparaison d'une correction : ni ponctuation, ni espaces, ni casse ; accents conservés."""
    return _NON_WORD_RE.sub("", text or "").casefold()


def is_textual_only_correction(old_text: str, new_text: str) -> bool:
    """Vrai si la correction ne change que la forme du texte (ponctuation, casse,
    espaces, accents déjà présents) : règle de texte, pas une erreur de
    reconnaissance audio → aucun échantillon WAV/LoRA à enregistrer.

    Un changement de lettres (« bonjour » → « bonsoir ») reste une correction
    acoustique. Un texte vide n'est jamais classé « règle de texte ».
    """
    old_key = _comparison_key(old_text)
    new_key = _comparison_key(new_text)
    if not old_key or not new_key:
        return False
    return old_key == new_key
