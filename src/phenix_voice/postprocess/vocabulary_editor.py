"""Éditeur local du vocabulaire (issue #44).

Deux responsabilités, sans Qt (testable seule) :

- **lecture du dictionnaire** : montre par défaut uniquement les paires
  personnelles écrites/orales (`spoken_forms.json`) — c'est un dictionnaire
  éditable, pas un historique des souffles. Les règles apprises et les
  vocabulaires de référence ne sont inclus que sur demande explicite ;
- **écriture** : créer, modifier ou supprimer une paire orale → écrite sans
  dépendre d'un souffle récent, puis rafraîchir immédiatement les caches
  (`load_personal_vocabulary()` et `strict_lexicon.refresh()`).

Toutes les données restent sous `user_data/` (ignoré par Git) : rien n'est
versionné. L'interface Qt correspondante vit dans `ui/vocabulary_editor.py`.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from phenix_voice.postprocess.dragon_vocab import parse_dragon_export
from phenix_voice.postprocess.lexical_filter import invalidate_personal_vocabulary
from phenix_voice.postprocess.strict_lexicon import refresh as refresh_strict_lexicon
from phenix_voice.postprocess.symbols import SpokenFormStore

# Identifiants de source (stables pour les tests) et libellés affichés.
SOURCE_SPOKEN_FORMS = "spoken_forms"
SOURCE_LEARNED_RULES = "learned_rules"
SOURCE_DRAGON_PERSONAL = "dragon_personal"
SOURCE_DRAGON_OCR = "dragon_ocr"

SOURCE_LABELS: dict[str, str] = {
    SOURCE_SPOKEN_FORMS: "Formes orales personnelles",
    SOURCE_LEARNED_RULES: "Règles apprises",
    SOURCE_DRAGON_PERSONAL: "Vocabulaire Dragon importé",
    SOURCE_DRAGON_OCR: "Vocabulaire Dragon (OCR)",
}

DEFAULT_SPOKEN_FORMS_PATH = Path("user_data/spoken_forms.json")
DEFAULT_RULES_PATH = Path("user_data/learned_rules.json")
DEFAULT_DRAGON_PERSONAL_PATH = Path("user_data/dragon_vocab.json")
DEFAULT_DRAGON_OCR_PATHS = (
    Path("user_data/dragon_vocab_clean.json"),
    Path("user_data/dragon_vocab_editor.json"),
)


@dataclass(frozen=True)
class VocabularyEntry:
    """Une paire connue du vocabulaire local, avec sa provenance.

    `editable` : seul le dictionnaire personnel de formes orales est modifiable
    depuis l'éditeur ; les règles apprises et les vocabulaires importés sont
    affichés pour être vus, jamais réécrits à la main (une règle apprise se
    corrige par le flux de correction, qui trace son origine).
    """

    spoken: str
    written: str
    source: str
    editable: bool = False


class VocabularyEditor:
    """Lecture consolidée et écriture du vocabulaire local (issue #44).

    Les chemins sont injectables (tests, profil alternatif). Chaque écriture
    recharge les caches de l'application : la modification est visible
    immédiatement, sans redémarrage ni attente du cache TTL.
    """

    def __init__(
        self,
        spoken_forms_path: str | Path = DEFAULT_SPOKEN_FORMS_PATH,
        rules_path: str | Path = DEFAULT_RULES_PATH,
        dragon_personal_path: str | Path = DEFAULT_DRAGON_PERSONAL_PATH,
        dragon_ocr_paths: Iterable[str | Path] = DEFAULT_DRAGON_OCR_PATHS,
    ) -> None:
        """Mémorise les chemins des quatre sources locales du vocabulaire."""
        self.spoken_forms_path = Path(spoken_forms_path)
        self.rules_path = Path(rules_path)
        self.dragon_personal_path = Path(dragon_personal_path)
        self.dragon_ocr_paths = tuple(Path(p) for p in dragon_ocr_paths)

    # ------------------------------------------------------------------
    # Lecture
    # ------------------------------------------------------------------

    def _store(self) -> SpokenFormStore:
        """Relit le fichier courant : l'application a pu le modifier entre-temps."""
        return SpokenFormStore(self.spoken_forms_path)

    @staticmethod
    def _read_json(path: Path) -> dict:
        """Contenu JSON d'un fichier, ou dictionnaire vide s'il est absent/illisible."""
        if not path.exists():
            return {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return {}
        return data if isinstance(data, dict) else {}

    def entries(
        self, *, include_learned: bool = False, include_reference: bool = False
    ) -> list[VocabularyEntry]:
        """Paires du dictionnaire personnel, dédupliquées, avec provenance.

        Par défaut, seules les formes orales personnelles sont retournées :
        l'éditeur doit montrer un dictionnaire, pas l'historique des
        corrections. `include_learned` ajoute les règles apprises (issues des
        validations) et `include_reference` les vocabulaires importés, pour un
        affichage technique sur demande.
        """
        result: list[VocabularyEntry] = []
        seen: set[tuple[str, str]] = set()

        def add(spoken: str, written: str, source: str, editable: bool = False) -> None:
            """Ajoute une entrée si elle n'est pas déjà connue à l'identique."""
            spoken = (spoken or "").strip()
            written = (written or "").strip()
            if not spoken and not written:
                return
            key = (spoken.casefold(), written.casefold())
            if key in seen:
                return
            seen.add(key)
            result.append(VocabularyEntry(spoken, written, source, editable))

        for spoken, written in sorted(self._store().forms.items(), key=_sort_pair):
            add(spoken, written, SOURCE_SPOKEN_FORMS, editable=True)

        if include_learned:
            rules = self._read_json(self.rules_path)
            for bucket in ("word_rules", "utterance_rules"):
                raw = rules.get(bucket)
                if isinstance(raw, dict):
                    for spoken, written in sorted(raw.items(), key=_sort_pair):
                        add(str(spoken), str(written), SOURCE_LEARNED_RULES)

        if include_reference:
            personal = self._read_json(self.dragon_personal_path)
            for word in sorted((str(w) for w in (personal.get("words") or ())), key=str.casefold):
                add("", word, SOURCE_DRAGON_PERSONAL)

            for path in self.dragon_ocr_paths:
                data = self._read_json(path)
                items = data.get("entries") or data.get("pairs") or ()
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    add(
                        str(item.get("oral") or ""),
                        str(item.get("written") or ""),
                        SOURCE_DRAGON_OCR,
                    )
        return result

    # ------------------------------------------------------------------
    # Écriture
    # ------------------------------------------------------------------

    def add_pair(self, spoken: str, written: str) -> bool:
        """Crée une paire orale → écrite ; refuse une forme orale déjà existante."""
        store = self._store()
        if (spoken or "").strip() in store.forms:
            return False
        ok = store.set_pair(spoken, written)
        if ok:
            self._after_change()
        return ok

    def update_pair(self, old_spoken: str, spoken: str, written: str) -> bool:
        """Remplace la paire `old_spoken` par `spoken` → `written`."""
        ok = self._store().update(old_spoken, spoken, written)
        if ok:
            self._after_change()
        return ok

    def remove_pair(self, spoken: str) -> bool:
        """Supprime la paire personnelle dont la forme orale est `spoken`."""
        ok = self._store().remove(spoken)
        if ok:
            self._after_change()
        return ok

    def import_dragon_xml(self, path: str | Path) -> tuple[int, int]:
        """Importe un export XML Dragon : paires orales et mots écrits.

        Retourne `(paires ajoutées, mots ajoutés)`. Les paires avec forme
        orale vont dans `spoken_forms.json` ; les mots sans forme orale sont
        fusionnés dans `dragon_vocab.json` (jamais de prononciation inventée).
        Les doublons sont ignorés.
        """
        pairs = parse_dragon_export(path)
        store = self._store()
        added_pairs = 0
        written_only: list[str] = []
        for oral, written in pairs:
            if not written:
                continue
            if oral:
                # Ne jamais écraser une paire existante : l'import complète,
                # il ne remplace pas silencieusement une forme déjà validée.
                if oral not in store.forms and store.set_pair(oral, written):
                    added_pairs += 1
            else:
                written_only.append(written)
        added_words = self._merge_dragon_words(written_only)
        if added_pairs or added_words:
            self._after_change()
        return added_pairs, added_words

    def _merge_dragon_words(self, words: Iterable[str]) -> int:
        """Fusionne des formes écrites dans `dragon_vocab.json` ; retourne le nombre ajouté."""
        existing: list[str] = []
        payload = self._read_json(self.dragon_personal_path)
        for word in payload.get("words") or ():
            clean = str(word).strip()
            if clean:
                existing.append(clean)
        known = {word.casefold() for word in existing}
        added = 0
        for word in words:
            clean = (word or "").strip()
            if clean and clean.casefold() not in known:
                existing.append(clean)
                known.add(clean.casefold())
                added += 1
        if added:
            self.dragon_personal_path.parent.mkdir(parents=True, exist_ok=True)
            merged = dict(payload)
            merged["words"] = sorted(existing, key=str.casefold)
            self.dragon_personal_path.write_text(
                json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        return added

    def _after_change(self) -> None:
        """Rend la modification visible immédiatement dans toute l'application."""
        invalidate_personal_vocabulary()
        refresh_strict_lexicon()


def _sort_pair(pair: tuple[str, str]) -> tuple[str, str]:
    """Clé de tri insensible à la casse d'une paire (orale, écrite)."""
    return (str(pair[0]).casefold(), str(pair[1]).casefold())
