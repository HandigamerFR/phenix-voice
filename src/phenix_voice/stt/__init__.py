"""Moteur de transcription Speech-to-Text (STT) local accéléré sur GPU AMD (Vulkan / DirectML).

Place dans le pipeline : **étage 2** (« Moteur Acoustique Adaptatif ») — reçoit
les segments audio validés par le VAD (étage 1, `phenix_voice.audio`) et renvoie
les hypothèses de texte au post-traitements (étage 3, `phenix_voice.postprocess`).

Entrées : segment audio mono 16 kHz float32.
Sorties : `TranscriptionResult` (texte principal, alternatives de correction,
confiance, timings).

Sous-modules :
- ``engine``                : moteur Whisper ONNX (DirectML / CPU) ;
- ``mel``                   : spectrogramme Log-Mel attendu par Whisper ;
- ``onnx_dynamic_encoder``  : patch du graphe ONNX pour durées dynamiques.
"""
