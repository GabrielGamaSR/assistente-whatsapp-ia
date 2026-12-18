"""Integração com a WhatsApp Cloud API (Meta).

O webhook segue o formato oficial da Meta e aceita mensagens de texto,
áudio e imagem. Baixar a mídia (áudio/imagem) exige WHATSAPP_TOKEN: a URL
temporária vem da Graph API (GET /{media-id}) e o arquivo é baixado dela
com o mesmo token. Sem token, ``download_media`` retorna ``None`` e quem
chama pede texto ao cliente, sem quebrar o fluxo.

O envio de volta só acontece se WHATSAPP_TOKEN e WHATSAPP_PHONE_NUMBER_ID
estiverem configurados; sem eles, a resposta é registrada no log (modo
demonstração).
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass

import httpx

logger = logging.getLogger(__name__)

GRAPH_API_VERSION = "v21.0"


@dataclass
class IncomingMessage:
    customer_id: str  # wa_id (telefone) de quem enviou
    customer_name: str
    text: str = ""  # corpo do texto, ou legenda da imagem
    message_id: str = ""
    message_type: str = "text"  # text | audio | image
    media_id: str = ""  # id da mídia na Meta (áudio/imagem)
    mime_type: str = ""


# Tipos de mídia que sabemos interpretar (transcrição/descrição).
MEDIA_TYPES = {"audio", "image"}


def parse_webhook_payload(payload: dict) -> list[IncomingMessage]:
    """Extrai mensagens de texto, áudio e imagem do payload da Cloud API.

    Ignora eventos de status (entregue/lido) e tipos que não interpretamos
    (documento, vídeo, figurinha, localização...). Áudio/imagem vêm com o
    ``media_id`` para download posterior via Graph API; a legenda da
    imagem, quando existe, vai em ``text``.
    """
    messages: list[IncomingMessage] = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            contacts = {
                contact.get("wa_id"): contact.get("profile", {}).get("name", "")
                for contact in value.get("contacts", [])
            }
            for item in value.get("messages", []):
                message_type = item.get("type", "")
                customer_id = item.get("from", "")
                if not customer_id:
                    continue
                if message_type == "text":
                    text = item.get("text", {}).get("body", "").strip()
                    if not text:
                        continue
                    messages.append(
                        IncomingMessage(
                            customer_id=customer_id,
                            customer_name=contacts.get(customer_id, ""),
                            text=text,
                            message_id=item.get("id", ""),
                        )
                    )
                elif message_type in MEDIA_TYPES:
                    media = item.get(message_type, {}) or {}
                    media_id = media.get("id", "")
                    if not media_id:
                        continue
                    messages.append(
                        IncomingMessage(
                            customer_id=customer_id,
                            customer_name=contacts.get(customer_id, ""),
                            text=(media.get("caption") or "").strip(),
                            message_id=item.get("id", ""),
                            message_type=message_type,
                            media_id=media_id,
                            mime_type=media.get("mime_type", ""),
                        )
                    )
    return messages


def download_media(media_id: str) -> tuple[bytes, str] | None:
    """Baixa uma mídia da Meta; retorna (bytes, mime_type) ou ``None``.

    Sem WHATSAPP_TOKEN não há como baixar (a URL da Graph API exige o
    token), então retorna ``None`` sem tentar rede. Qualquer falha também
    vira ``None``: o webhook responde pedindo texto em vez de dar erro.
    """
    token = os.getenv("WHATSAPP_TOKEN")
    if not token or not media_id:
        logger.info(
            "Mídia %s não baixada: WHATSAPP_TOKEN não configurado", media_id
        )
        return None
    headers = {"Authorization": f"Bearer {token}"}
    try:
        info = httpx.get(
            f"https://graph.facebook.com/{GRAPH_API_VERSION}/{media_id}",
            headers=headers,
            timeout=15.0,
        )
        info.raise_for_status()
        data = info.json()
        url = data.get("url", "")
        mime_type = data.get("mime_type", "")
        if not url:
            logger.warning("Graph API não retornou URL para a mídia %s", media_id)
            return None
        # A URL temporária também exige o token de acesso.
        file_response = httpx.get(url, headers=headers, timeout=30.0)
        file_response.raise_for_status()
        return file_response.content, mime_type
    except Exception:  # noqa: BLE001 - webhook deve sempre responder 200
        logger.exception("Falha ao baixar mídia %s da Graph API", media_id)
        return None


def send_whatsapp_message(customer_id: str, text: str) -> bool:
    """Envia a resposta pela Cloud API, se configurada. Retorna True se enviou."""
    token = os.getenv("WHATSAPP_TOKEN")
    phone_number_id = os.getenv("WHATSAPP_PHONE_NUMBER_ID")
    if not token or not phone_number_id:
        logger.info(
            "[demo] Resposta para %s (envio real desativado): %s", customer_id, text
        )
        return False
    try:
        response = httpx.post(
            f"https://graph.facebook.com/{GRAPH_API_VERSION}/{phone_number_id}/messages",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "messaging_product": "whatsapp",
                "to": customer_id,
                "type": "text",
                "text": {"body": text},
            },
            timeout=15.0,
        )
        response.raise_for_status()
        return True
    except Exception:  # noqa: BLE001 - webhook deve sempre responder 200
        logger.exception("Falha ao enviar mensagem pela WhatsApp Cloud API")
        return False
