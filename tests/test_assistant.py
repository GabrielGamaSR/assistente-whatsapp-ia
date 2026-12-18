import pytest
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.fixture()
def client(tmp_path, monkeypatch):
    # Sem chave de LLM e sem credenciais do WhatsApp: fallback extrativo.
    for var in (
        "OPENAI_API_KEY",
        "WHATSAPP_TOKEN",
        "WHATSAPP_PHONE_NUMBER_ID",
    ):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("WHATSAPP_VERIFY_TOKEN", "token-de-teste")
    # Admin de teste para os endpoints de gestão (JWT).
    monkeypatch.setenv("ADMIN_USERNAME", "admin")
    monkeypatch.setenv("ADMIN_PASSWORD", "senha-de-teste")
    monkeypatch.delenv("ADMIN_PASSWORD_HASH", raising=False)
    monkeypatch.setenv("JWT_SECRET_KEY", "segredo-de-teste-nao-usar-em-producao")
    app = create_app(f"sqlite:///{tmp_path}/teste.db")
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


def chat(client, message, customer_id="cliente-1"):
    response = client.post(
        "/api/chat",
        json={"customer_id": customer_id, "customer_name": "Maria", "message": message},
    )
    assert response.status_code == 200
    return response.json()


def test_health_e_demo(client):
    assert client.get("/health").json() == {"status": "ok"}
    for path in ("/", "/demo"):
        response = client.get(path)
        assert response.status_code == 200
        assert "Papelaria Horizonte" in response.text
        assert "cold start" in response.text


def test_resposta_fundamentada_preco_sem_chave(client):
    data = chat(client, "Qual o preço do caderno universitário?")
    assert "R$ 24,90" in data["reply"]
    assert data["source"] == "extrativo"  # fallback sem OPENAI_API_KEY
    assert data["handoff"] is False
    assert data["status"] == "bot"
    assert "Caderno universitário" in data["sources"]


def test_resposta_horario_sabado(client):
    data = chat(client, "Vocês abrem no sábado?")
    assert "sábado" in data["reply"].lower()
    assert "13h" in data["reply"]
    assert data["handoff"] is False


def test_saudacao(client):
    data = chat(client, "Olá!")
    assert "Papelaria Horizonte" in data["reply"]
    assert data["handoff"] is False


def test_handoff_cliente_pede_humano(client):
    data = chat(client, "Quero falar com um atendente humano")
    assert data["handoff"] is True
    assert data["status"] == "human"

    # Depois do handoff, o robô não volta a responder o conteúdo.
    data = chat(client, "Qual o preço da caneta gel?")
    assert data["status"] == "human"
    assert "equipe" in data["reply"]


def test_handoff_assunto_fora_da_base(client):
    data = chat(client, "Vocês vendem passagem de avião para Marte?")
    assert data["handoff"] is True
    assert data["status"] == "human"
    assert "atendente humano" in data["reply"]


def test_historico_e_gestao_de_conversa(client):
    chat(client, "Qual o preço da mochila escolar?")
    conversations = client.get("/api/conversations").json()
    assert len(conversations) == 1
    conversation = conversations[0]
    assert conversation["customer_id"] == "cliente-1"
    assert [m["role"] for m in conversation["messages"]] == ["customer", "assistant"]
    assert "R$ 129,90" in conversation["messages"][1]["content"]

    # Equipe assume e depois devolve ao assistente.
    assumed = client.post(f"/api/conversations/{conversation['id']}/handoff").json()
    assert assumed["status"] == "human"
    resumed = client.post(f"/api/conversations/{conversation['id']}/resume").json()
    assert resumed["status"] == "bot"

    data = chat(client, "Quanto custa a encadernação?")
    assert "R$ 18,00" in data["reply"]


def test_base_de_conhecimento_crud_e_uso(client):
    created = client.post(
        "/api/knowledge",
        json={
            "title": "Cartolina colorida",
            "category": "produtos",
            "content": "A cartolina colorida custa R$ 3,50 a folha.",
        },
    )
    assert created.status_code == 201
    item_id = created.json()["id"]

    data = chat(client, "Qual o preço da cartolina colorida?")
    assert "R$ 3,50" in data["reply"]

    updated = client.put(
        f"/api/knowledge/{item_id}",
        json={
            "title": "Cartolina colorida",
            "category": "produtos",
            "content": "A cartolina colorida custa R$ 4,00 a folha.",
        },
    )
    assert updated.status_code == 200
    data = chat(client, "Qual o preço da cartolina colorida?", customer_id="cliente-2")
    assert "R$ 4,00" in data["reply"]

    assert client.delete(f"/api/knowledge/{item_id}").status_code == 204
    titles = [item["title"] for item in client.get("/api/knowledge").json()]
    assert "Cartolina colorida" not in titles


def test_empresa_exemplo_e_edicao(client):
    business = client.get("/api/business").json()
    assert business["name"] == "Papelaria Horizonte"

    business["opening_hours"] = "Horário de funcionamento: segunda a sexta, das 9h às 19h."
    updated = client.put("/api/business", json=business)
    assert updated.status_code == 200
    data = chat(client, "Qual o horário de funcionamento?")
    assert "19h" in data["reply"]


def test_webhook_verificacao(client):
    ok = client.get(
        "/webhook/whatsapp",
        params={
            "hub.mode": "subscribe",
            "hub.verify_token": "token-de-teste",
            "hub.challenge": "123456",
        },
    )
    assert ok.status_code == 200
    assert ok.text == "123456"

    denied = client.get(
        "/webhook/whatsapp",
        params={
            "hub.mode": "subscribe",
            "hub.verify_token": "errado",
            "hub.challenge": "123456",
        },
    )
    assert denied.status_code == 403


def _whatsapp_payload(text, customer_id="5534999990000"):
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "123456789",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                            "metadata": {
                                "display_phone_number": "553430000000",
                                "phone_number_id": "987654321",
                            },
                            "contacts": [
                                {"profile": {"name": "João"}, "wa_id": customer_id}
                            ],
                            "messages": [
                                {
                                    "from": customer_id,
                                    "id": "wamid.teste",
                                    "timestamp": "1765800000",
                                    "type": "text",
                                    "text": {"body": text},
                                }
                            ],
                        },
                    }
                ],
            }
        ],
    }


def test_webhook_mensagem_formato_meta(client):
    response = client.post(
        "/webhook/whatsapp", json=_whatsapp_payload("Quanto custa a caneta gel?")
    )
    assert response.status_code == 200
    data = response.json()
    assert data["processed"] == 1
    reply = data["replies"][0]
    assert "R$ 6,90" in reply["reply"]
    # Sem WHATSAPP_TOKEN/PHONE_NUMBER_ID, não envia de verdade, só registra.
    assert reply["sent_via_whatsapp"] is False

    conversations = client.get("/api/conversations").json()
    assert conversations[0]["customer_id"] == "5534999990000"
    assert conversations[0]["customer_name"] == "João"


def test_webhook_ignora_status(client):
    payload = {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                            "statuses": [{"id": "wamid.x", "status": "delivered"}],
                        },
                    }
                ]
            }
        ],
    }
    response = client.post("/webhook/whatsapp", json=payload)
    assert response.status_code == 200
    assert response.json()["processed"] == 0
