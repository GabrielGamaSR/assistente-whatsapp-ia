"""Motor do assistente: busca na base, responde fundamentado e faz handoff."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from .knowledge import KnowledgeIndex, SearchHit, normalize
from .llm import chat_completion
from .models import Business, Conversation, KnowledgeItem, Message

# Abaixo deste score de similaridade, a resposta é considerada não confiável
# e a conversa é transferida para um humano em vez de inventar informação.
MIN_CONFIDENCE = 0.08

HUMAN_REQUEST_PATTERNS = [
    r"\batendente\b",
    r"\bhumano\b",
    r"\bfalar com (uma? )?(pessoa|alguem|gerente|responsavel)\b",
    r"\bquero (um|uma) (atendente|humano|pessoa)\b",
    r"\btransfer(ir|e|encia)\b",
    r"\breclamacao\b",
    r"\breclamar\b",
]

GREETING_PATTERN = re.compile(
    r"^\s*(oi|ola|bom dia|boa tarde|boa noite|e ai|opa)\b[!. ]*$"
)


@dataclass
class AssistantReply:
    conversation_id: int
    reply: str
    status: str  # bot | human
    handoff: bool
    source: str  # llm | extrativo | handoff | saudacao
    confidence: float | None = None
    sources: list[str] = field(default_factory=list)


def wants_human(message: str) -> bool:
    text = normalize(message)
    return any(re.search(pattern, text) for pattern in HUMAN_REQUEST_PATTERNS)


def _get_or_create_conversation(
    db: Session, customer_id: str, customer_name: str = ""
) -> Conversation:
    conversation = db.scalar(
        select(Conversation).where(Conversation.customer_id == customer_id)
    )
    if conversation is None:
        conversation = Conversation(customer_id=customer_id, customer_name=customer_name)
        db.add(conversation)
        db.flush()
    elif customer_name and not conversation.customer_name:
        conversation.customer_name = customer_name
    return conversation


def _knowledge_documents(db: Session) -> list[tuple[str, str, str]]:
    documents: list[tuple[str, str, str]] = []
    business = db.scalar(select(Business).where(Business.id == 1))
    if business is not None:
        documents.append(
            (
                "Sobre a loja",
                "empresa",
                f"{business.name}. {business.description} "
                f"{business.opening_hours} Endereço: {business.address}. "
                f"Telefone: {business.phone}.",
            )
        )
        if business.opening_hours:
            documents.append(("Horário de funcionamento", "empresa", business.opening_hours))
    items = db.scalars(
        select(KnowledgeItem).where(KnowledgeItem.active.is_(True))
    ).all()
    documents.extend((item.title, item.category, item.content) for item in items)
    return documents


def _extractive_answer(hits: list[SearchHit]) -> str:
    """Resposta sem LLM: usa o trecho mais relevante, sem inventar nada."""
    best = hits[0]
    text = best.text
    # Remove o título repetido no início do trecho indexado.
    prefix = f"{best.title}. "
    if text.startswith(prefix):
        text = text[len(prefix):]
    return text.strip()


def _llm_answer(
    db: Session, conversation: Conversation, message: str, hits: list[SearchHit]
) -> str | None:
    business = db.scalar(select(Business).where(Business.id == 1))
    business_name = business.name if business else "a loja"
    context = "\n\n".join(f"[{hit.title}] {hit.text}" for hit in hits)
    history = db.scalars(
        select(Message)
        .where(Message.conversation_id == conversation.id)
        .order_by(Message.id.desc())
        .limit(6)
    ).all()
    history_messages = [
        {
            "role": "user" if item.role == "customer" else "assistant",
            "content": item.content,
        }
        for item in reversed(history)
        # Resposta manual da equipe entra como fala da loja no contexto.
        if item.role in {"customer", "assistant", "human"}
    ]
    messages = [
        {
            "role": "system",
            "content": (
                f"Você é o assistente de atendimento da {business_name} no WhatsApp. "
                "Responda em português, de forma curta e cordial, usando SOMENTE as "
                "informações da base de conhecimento abaixo. Nunca invente preços, "
                "prazos, produtos ou políticas. Se a informação não estiver na base, "
                "diga que vai transferir para um atendente humano.\n\n"
                f"Base de conhecimento:\n{context}"
            ),
        },
        *history_messages,
        {"role": "user", "content": message},
    ]
    return chat_completion(messages)


def handle_message(
    db: Session,
    customer_id: str,
    message: str,
    customer_name: str = "",
    customer_source: str = "",
) -> AssistantReply:
    """Responde uma mensagem do cliente.

    ``customer_source`` registra a origem no histórico quando o texto veio
    de mídia interpretada (``audio_transcrito`` / ``imagem_descrita``).
    """
    conversation = _get_or_create_conversation(db, customer_id, customer_name)
    db.add(
        Message(
            conversation_id=conversation.id,
            role="customer",
            content=message,
            source=customer_source,
        )
    )
    db.flush()

    business = db.scalar(select(Business).where(Business.id == 1))
    business_name = business.name if business else "nossa loja"

    def finish(
        reply: str,
        source: str,
        handoff: bool = False,
        confidence: float | None = None,
        sources: list[str] | None = None,
    ) -> AssistantReply:
        if handoff:
            conversation.status = "human"
        db.add(
            Message(
                conversation_id=conversation.id,
                role="assistant",
                content=reply,
                source=source,
                confidence=confidence,
            )
        )
        db.commit()
        return AssistantReply(
            conversation_id=conversation.id,
            reply=reply,
            status=conversation.status,
            handoff=handoff,
            source=source,
            confidence=confidence,
            sources=sources or [],
        )

    # Conversa já assumida por humano: o robô não responde o conteúdo.
    if conversation.status == "human":
        return finish(
            "Sua conversa já está com nossa equipe. Um atendente humano "
            "responde por aqui em instantes, dentro do horário de funcionamento.",
            source="handoff",
            handoff=True,
        )

    if wants_human(message):
        conversation.handoff_reason = "Cliente pediu atendente humano"
        return finish(
            "Claro! Vou transferir você para um atendente humano. "
            "Aguarde um instante, por favor.",
            source="handoff",
            handoff=True,
        )

    if GREETING_PATTERN.match(normalize(message)):
        return finish(
            f"Olá! Bem-vindo(a) à {business_name}. Posso ajudar com preços, "
            "horários, entrega e formas de pagamento. O que você procura?",
            source="saudacao",
        )

    index = KnowledgeIndex(_knowledge_documents(db))
    hits = [hit for hit in index.search(message, top_k=3) if hit.score >= MIN_CONFIDENCE]

    if not hits:
        conversation.handoff_reason = "Assunto fora da base de conhecimento"
        return finish(
            "Não tenho essa informação aqui comigo. Vou transferir você para "
            "um atendente humano que pode ajudar melhor. Aguarde um instante.",
            source="handoff",
            handoff=True,
            confidence=0.0,
        )

    confidence = round(hits[0].score, 4)
    sources = list(dict.fromkeys(hit.title for hit in hits))

    llm_reply = _llm_answer(db, conversation, message, hits)
    if llm_reply:
        return finish(
            llm_reply, source="llm", confidence=confidence, sources=sources
        )

    return finish(
        _extractive_answer(hits),
        source="extrativo",
        confidence=confidence,
        sources=sources,
    )


MEDIA_FALLBACK_REPLIES = {
    "audio": (
        "Recebi seu áudio, mas não consegui ouvi-lo por aqui agora. "
        "Você pode escrever sua pergunta em texto, por favor? Assim "
        "respondo na hora."
    ),
    "image": (
        "Recebi sua imagem, mas não consegui visualizá-la por aqui agora. "
        "Você pode descrever em texto o que procura, por favor? Assim "
        "respondo na hora."
    ),
}


def handle_unreadable_media(
    db: Session, customer_id: str, customer_name: str, media_type: str
) -> AssistantReply:
    """Mídia que não deu para baixar/interpretar: pede texto, sem quebrar.

    Registra o recebimento e a resposta no histórico (a equipe vê no
    painel que chegou um áudio/imagem) e mantém o status da conversa:
    se já está com humano, não promete resposta automática.
    """
    conversation = _get_or_create_conversation(db, customer_id, customer_name)
    label = "áudio" if media_type == "audio" else "imagem"
    db.add(
        Message(
            conversation_id=conversation.id,
            role="customer",
            content=f"[{label} recebido]",
            source=f"{media_type}_nao_interpretado",
        )
    )
    if conversation.status == "human":
        reply = (
            "Sua conversa já está com nossa equipe. Um atendente humano "
            "responde por aqui em instantes, dentro do horário de "
            "funcionamento."
        )
        source = "handoff"
        handoff = True
    else:
        reply = MEDIA_FALLBACK_REPLIES.get(
            media_type, MEDIA_FALLBACK_REPLIES["image"]
        )
        source = "fallback_midia"
        handoff = False
    db.add(
        Message(
            conversation_id=conversation.id,
            role="assistant",
            content=reply,
            source=source,
        )
    )
    db.commit()
    return AssistantReply(
        conversation_id=conversation.id,
        reply=reply,
        status=conversation.status,
        handoff=handoff,
        source=source,
    )
