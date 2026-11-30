#!/bin/bash
# Lanceur macOS (double-clic dans le Finder) : équivalent de Lancer_Phenix_Voice.bat.
cd "$(dirname "$0")" || exit 1
exec ./.venv/bin/python -m phenix_voice.main --mute "$@"
