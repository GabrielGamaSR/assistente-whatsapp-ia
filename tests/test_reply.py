"""Resposta manual da equipe pelo painel (POST /api/conversations/{id}/reply).

Sem WHATSAPP_TOKEN/WHATSAPP_PHONE_NUMBER_ID a mensagem fica só no
histórico e ``delivered`` volta False; com o envio configurado (mockado),
``delivered`` volta True.
"""

import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app.main import create_app


@pytest.fixture()
def client(tmp_path, monkeypatch):
    for var in (
        "OPENAI_API_KEY",
        "WHATSAPP_TOKEN",
        "WHATSAPP_PHONE_NUMBER_ID",
    ):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("WHATSAPP_VERIFY_TOKEN", "token-de-teste")
    monkeypatch.setenv("ADMIN_USERNAME", "admin")
    monkeypatch.setenv("ADMIN_PASSWORD", "senha-de-teste")
    monkeypatch.delenv("ADMIN_PASSWORD_HASH", raising=False)
    monkeypatch.setenv("JWT_SECRET_KEY", "segredo-de-teste-nao-usar-em-producao")
    app = create_app(f"sqlite:///{tmp_path}/reply.db")
    with TestClient(app) as test_client:
        login = test_client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "senha-de-teste"},
        )
        assert login.status_code == 200
        test_client.headers["Authorization"] = (
            f"Bearer {login.json()['access_token']}"
        )
        yield test_client


def _conversa(client, customer_id="5534999990000"):
    chat = client.post(
        "/api/chat",
        json={
            "customer_id": customer_id,
            "customer_name": "João",
            "message": "Quero falar com um atendente humano",
        },
    )
    assert chat.status_code == 200
    return chat.json()["conversation_id"]


def test_reply_sem_token_retorna_401(client):
    conversation_id = _conversa(client)
    response = client.post(
        f"/api/conversations/{conversation_id}/reply",
        json={"message": "Olá, sou da equipe!"},
        headers={"Authorization": ""},
    )
    assert response.status_code == 401
    assert response.headers.get("www-authenticate") == "Bearer"


def test_reply_com_token_registra_sem_whatsapp_configurado(client):
    conversation_id = _conversa(client)
    response = client.post(
        f"/api/conversations/{conversation_id}/reply",
        json={"message": "  Olá, João! Como posso ajudar?  "},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["conversation_id"] == conversation_id
    # Sem WHATSAPP_TOKEN + WHATSAPP_PHONE_NUMBER_ID nada sai de verdade.
    assert data["delivered"] is False
    assert data["status"] == "human"
    assert data["message"]["role"] == "human"
    assert data["message"]["source"] == "resposta_manual"
    assert data["message"]["content"] == "Olá, João! Como posso ajudar?"

    # A mensagem aparece no histórico da conversa.
    conversa = client.get(f"/api/conversations/{conversation_id}").json()
    ultima = conversa["messages"][-1]
    assert ultima["role"] == "human"
    assert ultima["content"] == "Olá, João! Como posso ajudar?"
    assert conversa["status"] == "human"


def test_reply_com_whatsapp_configurado_entrega(client, monkeypatch):
    enviados = []

    def fake_send(customer_id, text):
        enviados.append((customer_id, text))
        return True

    monkeypatch.setattr(main_module, "send_whatsapp_message", fake_send)
    conversation_id = _conversa(client)
    response = client.post(
        f"/api/conversations/{conversation_id}/reply",
        json={"message": "Seu pedido saiu para entrega."},
    )
    assert response.status_code == 200
    assert response.json()["delivered"] is True
    assert enviados == [("5534999990000", "Seu pedido saiu para entrega.")]


def test_reply_conversa_inexistente_retorna_404(client):
    response = client.post(
        "/api/conversations/9999/reply",
        json={"message": "Olá!"},
    )
    assert response.status_code == 404


def test_reply_mensagem_vazia_retorna_422(client):
    conversation_id = _conversa(client)
    for message in ("", "   "):
        response = client.post(
            f"/api/conversations/{conversation_id}/reply",
            json={"message": message},
        )
        assert response.status_code == 422, message


def test_painel_tem_campo_de_resposta(client):
    response = client.get("/admin")
    assert response.status_code == 200
    assert "Enviar resposta" in response.text
    assert "/reply" in response.text
    assert "resposta manual da equipe" in response.text
