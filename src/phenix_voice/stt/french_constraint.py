"""Décodage contraint au français — prototype opt-in (retour terrain 19/12).

Le décodeur Whisper peut émettre n'importe quel token de son vocabulaire, y
compris des suites qui ne forment aucun mot français (« hypoters », « Vergul »).
Un filtre appliqué après coup ne peut que supprimer ou remplacer : il ne rend
pas le bon mot. Ce module masque donc les tokens **pendant** le décodage : à
chaque étape, seuls les tokens prolongeant un mot autorisé restent possibles.

L'autorité est la même que pour le reste du projet, sans donnée personnelle
publiée : Lexique383 (fréquences versionnées), vocabulaire personnel de
l'utilisateur, commandes et ponctuation dictée. Le vocabulaire personnel sert
aussi d'échappatoire : un nom propre que l'utilisateur ajoute devient décodable.

Prototype : activer avec ``PHENIX_CONSTRAIN_FRENCH=1``. Les tokens inconnus de
la contrainte ne sont jamais rendus impossibles par erreur : si le préfixe ne
correspond à aucun mot connu, le masque est désactivé pour cette étape.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

import numpy as np


@dataclass
class _Node:
    """Nœud du trie : suites de tokens possibles et fin de mot autorisé."""

    children: dict[int, "_Node"] = field(default_factory=dict)
    terminal: bool = False


def expand_french_forms(
    words: Iterable[str], validator: Callable[[str], bool] | None = None
) -> set[str]:
    """Ajoute les flexions régulières des bases réelles connues.

    Règles générales, aucun mot écrit à la main : un verbe du premier groupe
    donne ses formes en `-é/-és/-ée/-ées`, un adjectif en `-ant` ses formes
    `-ante/-antes`. Un `validator` (typiquement `is_real_word`) écarte les
    dérivées grossières : « laurier » est un nom et ne doit pas produire
    « lauriée », même si la règle morphologique le formule.
    """
    result = {word for word in words if word}
    for word in list(result):  # copie : on ajoute des formes pendant le parcours
        folded = word.casefold()
        if len(folded) < 5:
            continue
        variants: set[str] = set()
        if folded.endswith("er"):
            stem = folded[:-2]
            variants.update((stem + "é", stem + "és", stem + "ée", stem + "ées"))
        if folded.endswith("ant"):
            stem = folded[:-3]
            variants.update((stem + "ante", stem + "antes"))
        for variant in variants:
            for form in (variant, variant.capitalize()):
                if validator is None or validator(form):
                    result.add(form)
    return result


def _clean_token(token: str) -> str:
    """Texte lisible d'un token byte-pair (Whisper code l'espace en `Ġ`)."""
    return (token or "").replace("Ġ", " ").replace("Ċ", "\n").strip()


def expand_elisions(words: Iterable[str]) -> set[str]:
    """Ajoute les élisions courantes des mots à initiale vocalique ou `h` muet.

    Règle générale du français, sans liste de mots écrite à la main : `l'`,
    `d'`, `qu'`, `j'` et `m'` devant une voyelle (ex. `l'homme`, `qu'il`). On ne
    l'applique qu'aux mots courants fournis, pour garder un trie raisonnable.
    """
    initials = set("aeiouyàâäéèêëîïôùûüœæh")
    result: set[str] = set()
    for word in words:
        if not word or word[0].casefold() not in initials:
            continue
        for prefix in ("l", "d", "qu", "j", "m"):
            form = prefix + "'" + word
            result.add(form)
            result.add(form.capitalize())
    return result


def is_separator_token(token: str) -> bool:
    """Vrai si le token ne contient que des espaces ou de la ponctuation.

    L'apostrophe est incluse : c'est un séparateur *autorisé*, mais pas une
    coupure de mot — les formes élidées (« l'homme ») sont dans le trie.
    """
    cleaned = _clean_token(token)
    return not cleaned or all(not character.isalnum() for character in cleaned)


def is_word_break(token: str) -> bool:
    """Vrai si le token coupe réellement le mot en cours (hors apostrophe).

    Un token comme « ferm » commence par un espace mais porte le début du mot
    suivant : il ne doit PAS être confondu avec un séparateur, sinon la suite
    « parenthèse fermante » perd son préfixe. L'apostrophe, elle, reste dans
    le mot pour permettre les formes élidées sans autoriser « Enqu'être ».
    """
    raw = (token or "").replace("Ġ", " ").replace("Ċ", "\n")
    cleaned = raw.strip()
    if not cleaned:
        return True  # espace ou retour à la ligne seuls
    if raw[:1].isspace():
        return False  # début de mot suivant, à garder dans le préfixe
    return all(not character.isalnum() and character not in "'’" for character in cleaned)


class FrenchConstraint:
    """Masque les tokens qui ne peuvent pas former un mot français.

    Le trie est construit une seule fois à partir des mots autorisés, dans les
    deux variantes « mot » et « mot précédé d'un espace » (Whisper attache
    souvent l'espace au premier token du mot).
    """

    def __init__(self, tokenizer: Any, eot_token: int, words: Iterable[str]) -> None:
        """Prépare le trie et l'ensemble des tokens séparateurs.

        :param tokenizer: `tokenizers.Tokenizer` du modèle Whisper local.
        :param eot_token: identifiant du token de fin, borne des tokens texte.
        :param words: formes autorisées (lexique, personnel, commandes).
        """
        self.tokenizer = tokenizer
        self.eot_token = eot_token
        self.root = _Node()
        self.separators: set[int] = set()
        self._token_text: dict[int, str] = {}

        for token, token_id in tokenizer.get_vocab().items():
            if token_id < eot_token and is_separator_token(token):
                self.separators.add(token_id)

        for word in words:
            cleaned = (word or "").strip()
            if not cleaned:
                continue
            for variant in (cleaned, " " + cleaned):
                ids = tokenizer.encode(variant, add_special_tokens=False).ids
                if not ids or any(token_id >= eot_token for token_id in ids):
                    continue
                node = self.root
                for token_id in ids:
                    node = node.children.setdefault(token_id, _Node())
                node.terminal = True

        # La racine represente un mot vide : après une ponctuation, le décodeur
        # doit pouvoir finir ou commencer un nouveau mot.
        self.root.terminal = True
        # Un mot terminé doit pouvoir être suivi d'un nouveau mot : seuls les
        # tokens commençant par un espace ouvrent une nouvelle forme.
        self.word_starts = {
            token_id for token_id in self.root.children if self.text_of(token_id)[:1].isspace()
        }

    def text_of(self, token_id: int) -> str:
        """Texte décodé d'un token, mis en cache (appelé à chaque étape)."""
        if token_id not in self._token_text:
            self._token_text[token_id] = self.tokenizer.decode([token_id], skip_special_tokens=True)
        return self._token_text[token_id]

    def allowed_tokens(self, generated: list[int]) -> set[int] | None:
        """Tokens autorisés à l'étape suivante, ou `None` si le préfixe est inconnu.

        On remonte la suite de tokens depuis la fin jusqu'au dernier séparateur
        pour obtenir le mot en cours, puis on suit ce préfixe dans le trie. Un
        préfixe introuvable désactive la contrainte : mieux vaut laisser le
        modèle continuer que de casser la dictée sur une forme inattendue.
        """
        suffix: list[int] = []
        for token_id in reversed(generated):
            if token_id >= self.eot_token:
                continue
            text = self.text_of(token_id)
            if text[:1].isspace():
                # Token à espace initial : c'est le premier token du mot en
                # cours, on l'inclut et on ignore tout ce qui le précède.
                suffix.append(token_id)
                break
            if is_word_break(text):
                break
            suffix.append(token_id)
        node = self.root
        for token_id in reversed(suffix):
            following = node.children.get(token_id)
            if following is None:
                # Préfixe impossible : on interdit de prolonger ce mot, mais on
                # laisse le décodeur enchaîner sur un nouveau mot ou un signe.
                return self.separators | self.word_starts
            node = following
        allowed = set(node.children)
        if node.terminal:
            # Un mot inachevé ne peut ni s'arrêter ici ni accueillir une
            # apostrophe ou un signe : c'était la faille « Vir » / « Enqu'être ».
            allowed |= self.separators | self.word_starts | {self.eot_token}
        return allowed

    def mask(self, logits: "np.ndarray", generated: list[int]) -> "np.ndarray":
        """Applique le masque sur un copie des logits (pure, sans effet de bord)."""
        allowed = self.allowed_tokens(generated)
        if allowed is None:
            return logits
        masked = logits.copy()
        keep = np.zeros(len(masked), dtype=bool)
        keep[list(allowed)] = True
        masked[~keep] = -1e9
        return masked
