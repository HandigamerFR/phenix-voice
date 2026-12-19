"""Fenêtre locale d'édition du vocabulaire (issue #44).

Tableau **Forme orale / Forme écrite / Source** alimenté par
`postprocess.vocabulary_editor` : créer une paire sans dictée préalable,
modifier ou supprimer les formes personnelles, importer un export XML Dragon.
Aucune donnée n'est versionnée (tout vit sous `user_data/`, ignoré par Git).
"""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from phenix_voice.postprocess.vocabulary_editor import (
    SOURCE_LABELS,
    VocabularyEditor,
    VocabularyEntry,
)

# Plafond d'affichage : le vocabulaire OCR Dragon compte des dizaines de
# milliers d'entrées ; remplir la table avec toutes figerait l'interface.
MAX_DISPLAY_ROWS = 500


class VocabularyEditorWindow(QWidget):
    """Éditeur local du vocabulaire, ouvrable sans souffle récent."""

    def __init__(
        self,
        editor: VocabularyEditor | None = None,
        on_changed: Callable[[], None] | None = None,
    ) -> None:
        """Construit la fenêtre ; `on_changed` prévient le contrôleur après écriture."""
        super().__init__(None)
        self.editor = editor or VocabularyEditor()
        self.on_changed = on_changed
        self._entries: list[VocabularyEntry] = []
        self._rows: list[VocabularyEntry] = []
        self.setWindowTitle("Phénix Voice — Vocabulaire local")
        self.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.WindowStaysOnTopHint)
        # Ouvrir ne vole pas le focus du document ; un clic dans un champ suffit.
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setMinimumSize(820, 560)
        self._build_ui()
        self.refresh()

    # ------------------------------------------------------------------
    # Construction
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        """Assemble filtre, tableau, champs orale/écrite et boutons d'action."""
        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 8, 10, 8)
        outer.setSpacing(6)

        title = QLabel(
            "📖 Dictionnaire local — créez/modifiez/supprimez les paires "
            "« forme orale → forme écrite » sans dictée préalable."
        )
        title.setWordWrap(True)
        outer.addWidget(title)

        filter_row = QHBoxLayout()
        filter_row.addWidget(QLabel("🔎 Filtrer :"))
        self.filter_edit = QLineEdit()
        self.filter_edit.setPlaceholderText("forme orale, forme écrite ou source…")
        self.filter_edit.textChanged.connect(lambda _text: self._populate())
        filter_row.addWidget(self.filter_edit, stretch=1)
        outer.addLayout(filter_row)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(
            ["Forme orale", "Forme écrite", "Source", "Modifiable"]
        )
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.table.itemSelectionChanged.connect(self._on_selection_changed)
        outer.addWidget(self.table, stretch=1)

        form_row = QHBoxLayout()
        form_row.addWidget(QLabel("Forme orale :"))
        self.spoken_edit = QLineEdit()
        self.spoken_edit.setPlaceholderText("Ce que le logiciel entend (ex. « Bergune »)")
        form_row.addWidget(self.spoken_edit, stretch=1)
        form_row.addWidget(QLabel("Forme écrite :"))
        self.written_edit = QLineEdit()
        self.written_edit.setPlaceholderText("Ce qu'il doit écrire (ex. « Berghine »)")
        form_row.addWidget(self.written_edit, stretch=1)
        outer.addLayout(form_row)

        button_row = QHBoxLayout()
        self.add_btn = QPushButton("➕ Ajouter")
        self.add_btn.clicked.connect(self._on_add)
        button_row.addWidget(self.add_btn)
        self.update_btn = QPushButton("💾 Mettre à jour")
        self.update_btn.setEnabled(False)
        self.update_btn.clicked.connect(self._on_update)
        button_row.addWidget(self.update_btn)
        self.delete_btn = QPushButton("🗑 Supprimer")
        self.delete_btn.setEnabled(False)
        self.delete_btn.clicked.connect(self._on_delete)
        button_row.addWidget(self.delete_btn)
        self.import_btn = QPushButton("📥 Importer XML Dragon")
        self.import_btn.setToolTip(
            "Importe un export « liste de mots et expressions personnalisés » : "
            "les paires avec forme orale vont dans spoken_forms.json, les mots "
            "seuls dans dragon_vocab.json (aucune prononciation inventée)."
        )
        self.import_btn.clicked.connect(self._on_import_xml)
        button_row.addWidget(self.import_btn)
        self.refresh_btn = QPushButton("🔄 Rafraîchir")
        self.refresh_btn.clicked.connect(self.refresh)
        button_row.addWidget(self.refresh_btn)
        self.close_btn = QPushButton("✕ Fermer")
        self.close_btn.clicked.connect(self.close)
        button_row.addWidget(self.close_btn)
        outer.addLayout(button_row)

        self.status_label = QLabel("")
        self.status_label.setWordWrap(True)
        outer.addWidget(self.status_label)

    # ------------------------------------------------------------------
    # API appelée par le contrôleur
    # ------------------------------------------------------------------

    def open_with(self, spoken: str = "", written: str = "") -> None:
        """Affiche l'éditeur avec les champs pré-remplis (tous deux modifiables)."""
        self.spoken_edit.setText(spoken or "")
        self.written_edit.setText(written or "")
        self.refresh()
        self.show()
        self.raise_()

    def refresh(self) -> None:
        """Relit toutes les sources et réaffiche le tableau filtré."""
        self._entries = self.editor.entries()
        self._populate()

    # ------------------------------------------------------------------
    # Affichage
    # ------------------------------------------------------------------

    def _populate(self) -> None:
        """Remplit le tableau avec les entrées correspondant au filtre."""
        needle = self.filter_edit.text().strip().casefold()
        rows = [
            entry
            for entry in self._entries
            if not needle
            or needle in entry.spoken.casefold()
            or needle in entry.written.casefold()
            or needle in SOURCE_LABELS.get(entry.source, "").casefold()
        ]
        shown = rows[:MAX_DISPLAY_ROWS]
        self._rows = shown
        self.table.blockSignals(True)
        try:
            self.table.setRowCount(len(shown))
            for row, entry in enumerate(shown):
                values = (
                    entry.spoken,
                    entry.written,
                    SOURCE_LABELS.get(entry.source, entry.source),
                    "oui" if entry.editable else "lecture seule",
                )
                for column, value in enumerate(values):
                    item = QTableWidgetItem(value)
                    item.setToolTip(value)
                    self.table.setItem(row, column, item)
        finally:
            self.table.blockSignals(False)
        if len(rows) > len(shown):
            self._set_status(
                f"{len(shown)} ligne(s) affichée(s) sur {len(rows)} correspondance(s) "
                f"({len(self._entries)} au total) — affinez le filtre."
            )
        else:
            self._set_status(
                f"{len(shown)} ligne(s) affichée(s) sur {len(self._entries)} entrée(s) connue(s)."
            )

    def _selected_entry(self) -> VocabularyEntry | None:
        """Entrée de la ligne sélectionnée, ou `None`."""
        row = self.table.currentRow()
        if 0 <= row < len(self._rows):
            return self._rows[row]
        return None

    def _on_selection_changed(self) -> None:
        """Recopie la ligne sélectionnée dans les champs et règle les boutons."""
        entry = self._selected_entry()
        if entry is None:
            return
        self.spoken_edit.setText(entry.spoken)
        self.written_edit.setText(entry.written)
        self.update_btn.setEnabled(entry.editable)
        self.delete_btn.setEnabled(entry.editable)

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------

    def _on_add(self) -> None:
        """Crée la paire saisie (aucun souffle requis)."""
        spoken = self.spoken_edit.text().strip()
        written = self.written_edit.text().strip()
        if not spoken or not written:
            self._set_status("Renseignez la forme orale ET la forme écrite.")
            return
        if self.editor.add_pair(spoken, written):
            self.spoken_edit.clear()
            self.written_edit.clear()
            self._changed()
            self._set_status(f"Paire ajoutée : « {spoken} » → « {written} »")
        else:
            self._set_status(
                "Paire refusée : forme orale déjà existante, paire identique ou trop courte."
            )

    def _on_update(self) -> None:
        """Met à jour la paire personnelle sélectionnée."""
        entry = self._selected_entry()
        if entry is None or not entry.editable:
            self._set_status("Sélectionnez une forme orale personnelle (modifiable).")
            return
        spoken = self.spoken_edit.text().strip()
        written = self.written_edit.text().strip()
        if self.editor.update_pair(entry.spoken, spoken, written):
            self._changed()
            self._set_status(f"Paire mise à jour : « {spoken} » → « {written} »")
        else:
            self._set_status("Mise à jour refusée : paire invalide ou forme orale déjà utilisée.")

    def _on_delete(self) -> None:
        """Supprime la paire personnelle sélectionnée."""
        entry = self._selected_entry()
        if entry is None or not entry.editable:
            self._set_status("Sélectionnez une forme orale personnelle (modifiable).")
            return
        if self.editor.remove_pair(entry.spoken):
            self.spoken_edit.clear()
            self.written_edit.clear()
            self._changed()
            self._set_status(f"Paire supprimée : « {entry.spoken} »")
        else:
            self._set_status("Suppression impossible (paire déjà absente).")

    def _on_import_xml(self) -> None:
        """Choisit un export XML Dragon et l'importe localement."""
        path, _filter = QFileDialog.getOpenFileName(
            self, "Importer un export XML Dragon", "", "XML (*.xml);;Tous les fichiers (*)"
        )
        if not path:
            return
        try:
            pairs, words = self.editor.import_dragon_xml(path)
        except Exception as exc:  # XML illisible : on informe sans fermer la fenêtre
            self._set_status(f"Import impossible : {exc}")
            return
        self._changed()
        self._set_status(
            f"Import terminé : {pairs} paire(s) orale(s) et {words} mot(s) écrit(s) ajoutés."
        )

    def _changed(self) -> None:
        """Rafraîchit l'affichage puis prévient le contrôleur (rechargement en mémoire)."""
        self.refresh()
        if self.on_changed is not None:
            self.on_changed()

    def _set_status(self, text: str) -> None:
        """Affiche un message d'état lisible en bas de la fenêtre."""
        self.status_label.setText(text)
