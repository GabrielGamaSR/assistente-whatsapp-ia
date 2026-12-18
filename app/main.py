"""API do assistente de atendimento no WhatsApp com IA.

Endpoints:
- GET  / e /demo                     página de demonstração (chat simulado)
- GET  /health                       saúde do serviço
- POST /api/chat                     simula uma mensagem de cliente (demo)
- GET  /webhook/whatsapp             verificação do webhook (Meta)
- POST /webhook/whatsapp             recebe mensagens da WhatsApp Cloud API
- POST /api/auth/login               login do administrador (retorna JWT)

Endpoints de gestão (exigem JWT de admin no header Authorization):
- GET/PUT /api/business              dados da empresa
- GET/POST/PUT/DELETE /api/knowledge base de conhecimento
- GET  /api/conversations            lista conversas
- GET  /api/conversations/{id}       conversa com histórico
- POST /api/conversations/{id}/handoff  assumir conversa (humano)
- POST /api/conversations/{id}/resume   devolver conversa ao assistente

A demo pública e o webhook continuam abertos. As credenciais do admin e
o segredo do JWT vêm de variáveis de ambiente (veja app/auth.py e o
README); sem elas, a gestão responde 503 em vez de ficar aberta.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Generator
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, PlainTextResponse, Response
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from .assistant import handle_message
from .auth import (
    auth_configured,
    check_admin_credentials,
    create_access_token,
    expire_minutes,
    require_admin,
)
from .database import Base, make_session_factory
from .models import Business, Conversation, KnowledgeItem, Message
from .schemas import (
    BusinessIn,
    BusinessOut,
    ChatIn,
    ChatOut,
    ConversationOut,
    KnowledgeIn,
    KnowledgeOut,
    LoginIn,
    MessageOut,
    TokenOut,
)
from .seed import seed_sample_data
from .whatsapp import parse_webhook_payload, send_whatsapp_message

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).parent / "static"


def create_app(database_url: str | None = None) -> FastAPI:
    app = FastAPI(
        title="Assistente WhatsApp com IA",
        description=(
            "Atendimento automatizado no WhatsApp fundamentado na base de "
            "conhecimento do negócio, com transferência para humano."
        ),
        version="0.2.0",
    )
    session_factory: sessionmaker[Session] = make_session_factory(database_url)
    app.state.session_factory = session_factory

    # Cria tabelas e popula a loja de exemplo (idempotente).
    engine = session_factory.kw["bind"]
    Base.metadata.create_all(engine)
    with session_factory() as db:
        seed_sample_data(db)

    def get_db() -> Generator[Session, None, None]:
        with session_factory() as db:
            yield db

    # --- Demo e saúde -----------------------------------------------------
    @app.get("/", include_in_schema=False)
    @app.get("/demo", include_in_schema=False)
    def demo() -> FileResponse:
        return FileResponse(STATIC_DIR / "demo.html", media_type="text/html")

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    # --- Chat simulado (demo) --------------------------------------------
    @app.post("/api/chat", response_model=ChatOut)
    def chat(payload: ChatIn, db: Session = Depends(get_db)) -> ChatOut:
        result = handle_message(
            db, payload.customer_id, payload.message, payload.customer_name
        )
        return ChatOut(
            conversation_id=result.conversation_id,
            reply=result.reply,
            status=result.status,
            handoff=result.handoff,
            source=result.source,
            confidence=result.confidence,
            sources=result.sources,
        )

    # --- Webhook WhatsApp Cloud API ---------------------------------------
    @app.get("/webhook/whatsapp")
    def verify_webhook(
        hub_mode: str = Query(default="", alias="hub.mode"),
        hub_verify_token: str = Query(default="", alias="hub.verify_token"),
        hub_challenge: str = Query(default="", alias="hub.challenge"),
    ) -> PlainTextResponse:
        expected = os.getenv("WHATSAPP_VERIFY_TOKEN", "troque-este-token")
        if hub_mode == "subscribe" and hub_verify_token == expected:
            return PlainTextResponse(hub_challenge)
        raise HTTPException(status_code=403, detail="Token de verificação inválido")

    @app.post("/webhook/whatsapp")
    async def receive_webhook(
        request: Request, db: Session = Depends(get_db)
    ) -> dict:
        payload = await request.json()
        replies = []
        for incoming in parse_webhook_payload(payload):
            result = handle_message(
                db, incoming.customer_id, incoming.text, incoming.customer_name
            )
            sent = send_whatsapp_message(incoming.customer_id, result.reply)
            replies.append(
                {
                    "customer_id": incoming.customer_id,
                    "reply": result.reply,
                    "status": result.status,
                    "handoff": result.handoff,
                    "sent_via_whatsapp": sent,
                }
            )
        # A Meta espera 200 rápido; o corpo extra ajuda na demonstração/testes.
        return {"status": "ok", "processed": len(replies), "replies": replies}

    # --- Login do administrador -------------------------------------------
    @app.post("/api/auth/login", response_model=TokenOut)
    def login(payload: LoginIn) -> TokenOut:
        if not auth_configured():
            raise HTTPException(
                status_code=503,
                detail=(
                    "Autenticação de gestão não configurada. Defina "
                    "ADMIN_USERNAME, ADMIN_PASSWORD_HASH (ou ADMIN_PASSWORD) "
                    "e JWT_SECRET_KEY."
                ),
            )
        if not check_admin_credentials(payload.username, payload.password):
            raise HTTPException(
                status_code=401,
                detail="Usuário ou senha inválidos",
                headers={"WWW-Authenticate": "Bearer"},
            )
        return TokenOut(
            access_token=create_access_token(payload.username),
            expires_in=expire_minutes() * 60,
        )

    # --- Empresa (gestão, exige JWT) ---------------------------------------
    # A dependência require_admin protege todas as rotas de gestão abaixo.
    @app.get("/api/business", response_model=BusinessOut, dependencies=[Depends(require_admin)])
    def get_business(db: Session = Depends(get_db)) -> Business:
        business = db.scalar(select(Business).where(Business.id == 1))
        if business is None:
            raise HTTPException(status_code=404, detail="Empresa não cadastrada")
        return business

    @app.put("/api/business", response_model=BusinessOut, dependencies=[Depends(require_admin)])
    def update_business(
        payload: BusinessIn, db: Session = Depends(get_db)
    ) -> Business:
        business = db.scalar(select(Business).where(Business.id == 1))
        if business is None:
            business = Business(id=1)
            db.add(business)
        for field_name, value in payload.model_dump().items():
            setattr(business, field_name, value)
        db.commit()
        db.refresh(business)
        return business

    # --- Base de conhecimento ---------------------------------------------
    @app.get("/api/knowledge", response_model=list[KnowledgeOut], dependencies=[Depends(require_admin)])
    def list_knowledge(db: Session = Depends(get_db)) -> list[KnowledgeItem]:
        return list(db.scalars(select(KnowledgeItem).order_by(KnowledgeItem.id)).all())

    @app.post("/api/knowledge", response_model=KnowledgeOut, status_code=201, dependencies=[Depends(require_admin)])
    def create_knowledge(
        payload: KnowledgeIn, db: Session = Depends(get_db)
    ) -> KnowledgeItem:
        item = KnowledgeItem(**payload.model_dump())
        db.add(item)
        db.commit()
        db.refresh(item)
        return item

    @app.put("/api/knowledge/{item_id}", response_model=KnowledgeOut, dependencies=[Depends(require_admin)])
    def update_knowledge(
        item_id: int, payload: KnowledgeIn, db: Session = Depends(get_db)
    ) -> KnowledgeItem:
        item = db.get(KnowledgeItem, item_id)
        if item is None:
            raise HTTPException(status_code=404, detail="Item não encontrado")
        for field_name, value in payload.model_dump().items():
            setattr(item, field_name, value)
        db.commit()
        db.refresh(item)
        return item

    @app.delete("/api/knowledge/{item_id}", status_code=204, response_model=None, dependencies=[Depends(require_admin)])
    def delete_knowledge(item_id: int, db: Session = Depends(get_db)) -> Response:
        item = db.get(KnowledgeItem, item_id)
        if item is None:
            raise HTTPException(status_code=404, detail="Item não encontrado")
        db.delete(item)
        db.commit()
        return Response(status_code=204)

    # --- Conversas ----------------------------------------------------------
    def conversation_out(db: Session, conversation: Conversation) -> ConversationOut:
        messages = db.scalars(
            select(Message)
            .where(Message.conversation_id == conversation.id)
            .order_by(Message.id)
        ).all()
        return ConversationOut(
            id=conversation.id,
            customer_id=conversation.customer_id,
            customer_name=conversation.customer_name,
            status=conversation.status,
            handoff_reason=conversation.handoff_reason,
            created_at=conversation.created_at,
            updated_at=conversation.updated_at,
            messages=[MessageOut.model_validate(m, from_attributes=True) for m in messages],
        )

    @app.get("/api/conversations", response_model=list[ConversationOut], dependencies=[Depends(require_admin)])
    def list_conversations(db: Session = Depends(get_db)) -> list[ConversationOut]:
        conversations = db.scalars(
            select(Conversation).order_by(Conversation.updated_at.desc())
        ).all()
        return [conversation_out(db, conversation) for conversation in conversations]

    @app.get("/api/conversations/{conversation_id}", response_model=ConversationOut, dependencies=[Depends(require_admin)])
    def get_conversation(
        conversation_id: int, db: Session = Depends(get_db)
    ) -> ConversationOut:
        conversation = db.get(Conversation, conversation_id)
        if conversation is None:
            raise HTTPException(status_code=404, detail="Conversa não encontrada")
        return conversation_out(db, conversation)

    @app.post("/api/conversations/{conversation_id}/handoff", response_model=ConversationOut, dependencies=[Depends(require_admin)])
    def handoff_conversation(
        conversation_id: int, db: Session = Depends(get_db)
    ) -> ConversationOut:
        conversation = db.get(Conversation, conversation_id)
        if conversation is None:
            raise HTTPException(status_code=404, detail="Conversa não encontrada")
        conversation.status = "human"
        conversation.handoff_reason = "Assumida manualmente pela equipe"
        db.commit()
        db.refresh(conversation)
        return conversation_out(db, conversation)

    @app.post("/api/conversations/{conversation_id}/resume", response_model=ConversationOut, dependencies=[Depends(require_admin)])
    def resume_conversation(
        conversation_id: int, db: Session = Depends(get_db)
    ) -> ConversationOut:
        conversation = db.get(Conversation, conversation_id)
        if conversation is None:
            raise HTTPException(status_code=404, detail="Conversa não encontrada")
        conversation.status = "bot"
        conversation.handoff_reason = ""
        db.commit()
        db.refresh(conversation)
        return conversation_out(db, conversation)

    return app


app = create_app()
