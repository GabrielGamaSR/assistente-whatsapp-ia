"""Chamada opcional a um LLM compatível com a API da OpenAI (ex.: Groq)."""

from __future__ import annotations

import logging
import os

import httpx

logger = logging.getLogger(__name__)


def llm_configured() -> bool:
    return bool(os.getenv("OPENAI_API_KEY"))


def chat_completion(messages: list[dict[str, str]]) -> str | None:
    """Retorna o texto do LLM ou None se não configurado/falhar.

    Nunca levanta exceção para o fluxo de atendimento: em qualquer falha o
    chamador usa o fallback extrativo.
    """
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        return None
    base_url = os.getenv("OPENAI_BASE_URL", "https://api.groq.com/openai/v1").rstrip("/")
    model = os.getenv("OPENAI_MODEL", "openai/gpt-oss-120b")
    try:
        response = httpx.post(
            f"{base_url}/chat/completions",
            headers={"Authorization": f"Bearer {api_key}"},
            json={"model": model, "messages": messages, "temperature": 0.2},
            timeout=30.0,
        )
        response.raise_for_status()
        data = response.json()
        content = data["choices"][0]["message"]["content"]
        return content.strip() or None
    except Exception:  # noqa: BLE001 - fallback extrativo cobre a falha
        logger.exception("Falha ao chamar o LLM; usando fallback extrativo")
        return None
