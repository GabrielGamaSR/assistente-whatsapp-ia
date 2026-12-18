from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field, field_validator


class LoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=1, max_length=256)


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int  # segundos


class BusinessIn(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    description: str = ""
    opening_hours: str = ""
    address: str = ""
    phone: str = ""


class BusinessOut(BusinessIn):
    id: int


class KnowledgeIn(BaseModel):
    title: str = Field(min_length=1, max_length=180)
    category: str = Field(default="geral", max_length=80)
    content: str = Field(min_length=1)
    active: bool = True


class KnowledgeOut(KnowledgeIn):
    id: int


class ChatIn(BaseModel):
    customer_id: str = Field(min_length=1, max_length=80)
    customer_name: str = ""
    message: str = Field(min_length=1, max_length=4000)


class ChatOut(BaseModel):
    conversation_id: int
    reply: str
    status: str
    handoff: bool
    source: str
    confidence: float | None = None
    sources: list[str] = []


class MessageOut(BaseModel):
    id: int
    role: str
    content: str
    source: str
    confidence: float | None = None
    created_at: datetime


class ConversationOut(BaseModel):
    id: int
    customer_id: str
    customer_name: str
    status: str
    handoff_reason: str
    created_at: datetime
    updated_at: datetime
    messages: list[MessageOut] = []


class ReplyIn(BaseModel):
    """Resposta manual da equipe pelo painel de gestão."""

    message: str = Field(min_length=1, max_length=4000)

    @field_validator("message")
    @classmethod
    def message_not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("A mensagem não pode ser vazia")
        return value


class ReplyOut(BaseModel):
    conversation_id: int
    status: str  # conversa fica com a equipe (human) após a resposta manual
    delivered: bool  # True só se saiu de verdade pela WhatsApp Cloud API
    message: MessageOut
