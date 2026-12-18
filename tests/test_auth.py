"""Autenticação JWT dos endpoints de gestão.

Gestão (empresa, base de conhecimento, conversas) exige token de admin;
demo pública, chat simulado e webhook continuam abertos.
"""

import jwt
import pytest
from fastapi.testclient import TestClient

from app.auth import hash_password
from app.main import create_app

SECRET = "segredo-de-teste-nao-usar-em-producao"

MANAGEMENT_CALLS = [
    ("GET", "/api/business"),
    ("PUT", "/api/business"),
    ("GET", "/api/knowledge"),
    ("POST", "/api/knowledge"),
    ("PUT", "/api/knowledge/1"),
    ("DELETE", "/api/knowledge/1"),
    ("GET", "/api/conversations"),
    ("GET", "/api/conversations/1"),
    ("POST", "/api/conversations/1/handoff"),
    ("POST", "/api/conversations/1/resume"),
]


@pytest.fixture()
def client(tmp_path, monkeypatch):
    for var in ("OPENAI_API_KEY", "WHATSAPP_TOKEN", "WHATSAPP_PHONE_NUMBER_ID"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("WHATSAPP_VERIFY_TOKEN", "token-de-teste")
    monkeypatch.setenv("ADMIN_USERNAME", "admin")
    monkeypatch.setenv("ADMIN_PASSWORD", "senha-de-teste")
    monkeypatch.delenv("ADMIN_PASSWORD_HASH", raising=False)
    monkeypatch.setenv("JWT_SECRET_KEY", SECRET)
    app = create_app(f"sqlite:///{tmp_path}/auth.db")
    with TestClient(app) as test_client:
        yield test_client


def login(client, username="admin", password="senha-de-teste"):
    return client.post(
        "/api/auth/login", json={"username": username, "password": password}
    )


def auth_headers(client):
    response = login(client)
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_gestao_sem_token_retorna_401(client):
    for method, path in MANAGEMENT_CALLS:
        response = client.request(method, path, json={})
        assert response.status_code == 401, (method, path, response.text)
        assert response.headers.get("www-authenticate") == "Bearer"


def test_gestao_com_token_invalido_retorna_401(client):
    headers = {"Authorization": "Bearer token-invalido"}
    assert client.get("/api/conversations", headers=headers).status_code == 401
    # Token bem formado, mas assinado com outro segredo.
    forged = jwt.encode(
        {"sub": "admin", "role": "admin"}, "outro-segredo", algorithm="HS256"
    )
    headers = {"Authorization": f"Bearer {forged}"}
    assert client.get("/api/knowledge", headers=headers).status_code == 401


def test_login_valido_retorna_jwt_e_libera_gestao(client):
    response = login(client)
    assert response.status_code == 200
    data = response.json()
    assert data["token_type"] == "bearer"
    assert data["expires_in"] > 0
    payload = jwt.decode(data["access_token"], SECRET, algorithms=["HS256"])
    assert payload["sub"] == "admin"
    assert payload["role"] == "admin"

    headers = {"Authorization": f"Bearer {data['access_token']}"}
    assert client.get("/api/business", headers=headers).status_code == 200
    assert client.get("/api/knowledge", headers=headers).status_code == 200
    assert client.get("/api/conversations", headers=headers).status_code == 200
    created = client.post(
        "/api/knowledge",
        headers=headers,
        json={"title": "Item teste", "content": "Conteúdo de teste."},
    )
    assert created.status_code == 201


def test_login_senha_ou_usuario_errados_retorna_401(client):
    assert login(client, password="errada").status_code == 401
    assert login(client, username="outro").status_code == 401


def test_login_com_hash_pbkdf2(tmp_path, monkeypatch):
    monkeypatch.setenv("ADMIN_USERNAME", "admin")
    monkeypatch.delenv("ADMIN_PASSWORD", raising=False)
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", hash_password("senha-com-hash"))
    monkeypatch.setenv("JWT_SECRET_KEY", SECRET)
    app = create_app(f"sqlite:///{tmp_path}/hash.db")
    with TestClient(app) as client:
        assert login(client, password="senha-com-hash").status_code == 200
        assert login(client, password="errada").status_code == 401


def test_sem_configuracao_gestao_responde_503(tmp_path, monkeypatch):
    for var in (
        "ADMIN_USERNAME",
        "ADMIN_PASSWORD",
        "ADMIN_PASSWORD_HASH",
        "JWT_SECRET_KEY",
    ):
        monkeypatch.delenv(var, raising=False)
    app = create_app(f"sqlite:///{tmp_path}/sem-auth.db")
    with TestClient(app) as client:
        assert login(client).status_code == 503
        assert client.get("/api/conversations").status_code == 503
        # A demo continua aberta mesmo sem admin configurado.
        assert client.get("/health").status_code == 200


def test_demo_chat_e_webhook_continuam_abertos(client):
    assert client.get("/health").status_code == 200
    assert client.get("/demo").status_code == 200
    chat = client.post(
        "/api/chat",
        json={"customer_id": "cliente-1", "message": "Qual o preço da caneta gel?"},
    )
    assert chat.status_code == 200
    webhook = client.get(
        "/webhook/whatsapp",
        params={
            "hub.mode": "subscribe",
            "hub.verify_token": "token-de-teste",
            "hub.challenge": "123456",
        },
    )
    assert webhook.status_code == 200
    assert webhook.text == "123456"
