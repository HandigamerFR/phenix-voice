"""Writer asynchrone pour les journaux JSONL (issues #10/#11).

Une seule file de tâches par writer, un thread daemon, des handles de fichiers
réutilisés : plus d'ouverture/fermeture à chaque action, et plus de blocage du
thread GUI/STT pour écrire sur disque.
"""

from __future__ import annotations

import json
import queue
import threading
from pathlib import Path
from typing import Callable


class AsyncWriter:
    """Exécute les tâches d'écriture dans un thread dédié, dans l'ordre soumis."""

    def __init__(self) -> None:
        self._queue: queue.Queue[Callable[[], None] | None] = queue.Queue()
        self._handles: dict[Path, object] = {}
        # `write_jsonl_now()` peut être appelé par le thread GUI/STT alors que
        # le writer asynchrone écrit dans le même fichier : sans verrou, l'ordre
        # des lignes est non déterministe (test flaky 08/12).
        self._lock = threading.Lock()
        self._thread = threading.Thread(target=self._run, name="PhenixLogWriter", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        while True:
            task = self._queue.get()
            if task is None:
                break
            try:
                task()
            except Exception:
                # Un log qui échoue ne doit jamais tuer le writer.
                continue

    def submit(self, task: Callable[[], None]) -> None:
        """Soumet une tâche d'écriture (retour immédiat)."""
        self._queue.put(task)

    def write_jsonl(self, path: Path, record: dict) -> None:
        """Soumet l'écriture d'une ligne JSONL."""
        self.submit(lambda: self.write_jsonl_now(path, record))

    def write_jsonl_now(self, path: Path, record: dict) -> None:
        """Écriture synchrone, réservée aux tâches déjà exécutées dans le writer."""
        with self._lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            handle = self._handles.get(path)
            if handle is None:
                handle = path.open("a", encoding="utf-8")
                self._handles[path] = handle
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")  # type: ignore[attr-defined]
            handle.flush()  # type: ignore[attr-defined]

    def close(self) -> None:
        """Vide la file, ferme les handles et rejoint le thread."""
        self._queue.put(None)
        self._thread.join(timeout=2)
        with self._lock:
            for handle in self._handles.values():
                try:
                    handle.close()  # type: ignore[attr-defined]
                except Exception:
                    continue
            self._handles.clear()
