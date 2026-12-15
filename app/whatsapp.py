"""Integração com a WhatsApp Cloud API (Meta).

O webhook segue o formato oficial da Meta. O envio de volta só acontece se
WHATSAPP_TOKEN e WHATSAPP_PHONE_NUMBER_ID estiverem configurados; sem eles,
a resposta é registrada no log (modo demonstração), sem quebrar o fluxo.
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
    text: str
    message_id: str = ""


def parse_webhook_payload(payload: dict) -> list[IncomingMessage]:
    """Extrai mensagens de texto do payload oficial da Cloud API.

    Ignora eventos de status (entregue/lido) e tipos não textuais.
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
                if item.get("type") != "text":
                    continue
                customer_id = item.get("from", "")
                text = item.get("text", {}).get("body", "").strip()
                if not customer_id or not text:
                    continue
                messages.append(
                    IncomingMessage(
                        customer_id=customer_id,
                        customer_name=contacts.get(customer_id, ""),
                        text=text,
                        message_id=item.get("id", ""),
                    )
                )
    return messages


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
