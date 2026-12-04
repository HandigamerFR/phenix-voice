# -*- coding: utf-8 -*-
"""Issue #13 : ShadowBuffer partagé entre le thread STT et le thread GUI."""

from __future__ import annotations

import threading

from phenix_voice.os_control.shadow_buffer import ShadowBuffer


class FakeBuffer(ShadowBuffer):
    """Buffer sans Win32 pour tester l'accès concurrent."""

    def __init__(self, max_segments: int = 100):
        super().__init__(max_segments=max_segments)

    def _send_text(self, text):
        return len(text), {"send_ok": True}

    def _send_backspaces(self, count):
        return {"backspace_count": count, "send_ok": True}


def test_injections_concurrentes_sans_perte_de_segment():
    buf = FakeBuffer()
    threads = [
        threading.Thread(
            target=lambda i=i: buf.inject_and_record(f"mot{i} ", "source", audio_pcm=None)
        )
        for i in range(60)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(buf._segments) == 60
    assert len({seg.injected_text for seg in buf._segments}) == 60
