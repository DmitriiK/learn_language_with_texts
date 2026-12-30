"""Turkish speech to text with Azure fast transcription, using the same Speech key as the voiceover.

The model writes down what was said, mistakes included. No reference text is sent as a hint, since
that would hide them.
"""
import json
import os

import httpx

DEFAULT_MODEL = "MAI-Transcribe-2.5"
API_VERSION = "2025-10-15"


def transcribe(wav: bytes) -> str:
    """wav: 16 kHz mono PCM. Returns "" when no speech was heard."""
    key = os.environ["SPEECH_KEY"].strip()
    region = os.getenv("SPEECH_REGION", "westeurope").strip()
    definition = {"locales": ["tr"], "enhancedMode": {
        "enabled": True, "model": os.getenv("AZURE_STT_MODEL", DEFAULT_MODEL),
        "modelOptions": {"transcribeStyle": "verbatim"}}}
    response = httpx.post(
        f"https://{region}.api.cognitive.microsoft.com/speechtotext/transcriptions:transcribe",
        params={"api-version": API_VERSION}, headers={"Ocp-Apim-Subscription-Key": key}, timeout=60,
        files={"audio": ("answer.wav", wav, "audio/wav")}, data={"definition": json.dumps(definition)})
    if response.status_code != 200:
        raise RuntimeError(f"Speech to text failed: HTTP {response.status_code}: {response.text[:300]}")
    return " ".join(p["text"] for p in response.json().get("combinedPhrases", [])).strip()
