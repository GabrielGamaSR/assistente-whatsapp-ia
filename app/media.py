"""Transcrição de áudio e descrição de imagem via API compatível com OpenAI.

Usa a mesma chave/base do LLM (``OPENAI_API_KEY`` / ``OPENAI_BASE_URL``,
ex.: Groq):

- Áudio: ``POST {base}/audio/transcriptions`` (multipart), modelo em
  ``OPENAI_TRANSCRIPTION_MODEL`` (padrão ``whisper-large-v3-turbo``).
- Imagem: ``POST {base}/chat/completions`` com modelo de visão em
  ``OPENAI_VISION_MODEL`` (padrão ``qwen/qwen3.8-27b``, o mesmo do projeto
  irmão de gestão de documentos), imagem embutida como data URI.

Sem chave ou em qualquer falha, retorna ``None``: quem chama responde ao
cliente pedindo texto, sem quebrar o webhook (a Meta reenvia em erro 5xx).
"""

from __future__ import annotations

import base64
import logging
import os

import httpx

logger = logging.getLogger(__name__)

# Extensão por MIME, para nomear o arquivo enviado à transcrição.
_AUDIO_EXTENSIONS = {
    "audio/ogg": "ogg",
    "audio/opus": "opus",
    "audio/mpeg": "mp3",
    "audio/mp4": "m4a",
    "audio/x-m4a": "m4a",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
    "audio/webm": "webm",
    "audio/amr": "amr",
}


def _base_url() -> str:
    return os.getenv("OPENAI_BASE_URL", "https://api.groq.com/openai/v1").rstrip("/")


def transcribe_audio(data: bytes, mime_type: str = "audio/ogg") -> str | None:
    """Transcreve o áudio do cliente; ``None`` se não configurado/falhar."""
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key or not data:
        return None
    model = os.getenv("OPENAI_TRANSCRIPTION_MODEL", "whisper-large-v3-turbo")
    mime = (mime_type or "audio/ogg").split(";")[0].strip().lower()
    extension = _AUDIO_EXTENSIONS.get(mime, "ogg")
    try:
        response = httpx.post(
            f"{_base_url()}/audio/transcriptions",
            headers={"Authorization": f"Bearer {api_key}"},
            files={"file": (f"audio.{extension}", data, mime)},
            data={"model": model, "language": "pt", "response_format": "json"},
            timeout=60.0,
        )
        response.raise_for_status()
        text = (response.json().get("text") or "").strip()
        return text or None
    except Exception:  # noqa: BLE001 - webhook nunca pode quebrar por mídia
        logger.exception("Falha ao transcrever áudio do cliente")
        return None


def describe_image(
    data: bytes, mime_type: str = "image/jpeg", caption: str = ""
) -> str | None:
    """Descreve a imagem (com OCR do texto visível); ``None`` em falha."""
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key or not data:
        return None
    model = os.getenv("OPENAI_VISION_MODEL", "qwen/qwen3.8-27b")
    mime = (mime_type or "image/jpeg").split(";")[0].strip().lower()
    if not mime.startswith("image/"):
        mime = "image/jpeg"
    prompt = (
        "Um cliente enviou esta imagem pelo WhatsApp para uma loja. "
        "Descreva objetivamente o que aparece nela e transcreva, entre "
        "aspas, qualquer texto legível (produto, preço, documento). "
        "Responda em português, em no máximo 3 frases curtas, sem inventar "
        "informação que não esteja visível."
    )
    if caption.strip():
        prompt += f' A legenda enviada pelo cliente foi: "{caption.strip()}".'
    image_url = f"data:{mime};base64," + base64.b64encode(data).decode("ascii")
    try:
        response = httpx.post(
            f"{_base_url()}/chat/completions",
            headers={"Authorization": f"Bearer {api_key}"},
            json={
                "model": model,
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": prompt},
                            {"type": "image_url", "image_url": {"url": image_url}},
                        ],
                    }
                ],
                "temperature": 0.2,
            },
            timeout=60.0,
        )
        response.raise_for_status()
        content = response.json()["choices"][0]["message"]["content"]
        return content.strip() or None
    except Exception:  # noqa: BLE001 - webhook nunca pode quebrar por mídia
        logger.exception("Falha ao descrever imagem do cliente")
        return None
