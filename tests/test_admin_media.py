"""Painel /admin e webhook com áudio/imagem (mídia mockada, sem rede)."""

import pytest
from fastapi.testclient import TestClient

import app.main as main_module
import app.media as media_module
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
    app = create_app(f"sqlite:///{tmp_path}/admin-media.db")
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


def _payload(message, customer_id="5534999990000"):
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
                            "contacts": [
                                {"profile": {"name": "João"}, "wa_id": customer_id}
                            ],
                            "messages": [message],
                        },
                    }
                ],
            }
        ],
    }


def _audio_message(customer_id="5534999990000"):
    return {
        "from": customer_id,
        "id": "wamid.audio",
        "timestamp": "1765800000",
        "type": "audio",
        "audio": {"id": "media-audio-1", "mime_type": "audio/ogg; codecs=opus"},
    }


def _image_message(caption="", customer_id="5534999990000"):
    image = {"id": "media-imagem-1", "mime_type": "image/jpeg"}
    if caption:
        image["caption"] = caption
    return {
        "from": customer_id,
        "id": "wamid.imagem",
        "timestamp": "1765800000",
        "type": "image",
        "image": image,
    }


def test_admin_serve_pagina_de_login_e_painel(client):
    response = client.get("/admin")
    assert response.status_code == 200
    assert "Painel de gestão" in response.text
    assert "/api/auth/login" in response.text
    assert "Base de conhecimento" in response.text
    assert "Conversas" in response.text
    # Nenhuma chave no front-end.
    assert "OPENAI_API_KEY" not in response.text
    assert "WHATSAPP_TOKEN" not in response.text


def test_webhook_audio_sem_token_pede_texto_sem_quebrar(client):
    # Sem WHATSAPP_TOKEN não dá para baixar a mídia: fallback educado.
    response = client.post("/webhook/whatsapp", json=_payload(_audio_message()))
    assert response.status_code == 200
    data = response.json()
    assert data["processed"] == 1
    reply = data["replies"][0]
    assert reply["message_type"] == "audio"
    assert "áudio" in reply["reply"]
    assert "texto" in reply["reply"]
    assert reply["handoff"] is False

    # O recebimento fica registrado no histórico para a equipe ver.
    conversations = client.get("/api/conversations").json()
    sources = [m["source"] for m in conversations[0]["messages"]]
    assert "audio_nao_interpretado" in sources
    assert "fallback_midia" in sources


def test_webhook_audio_transcrito_alimenta_resposta(client, monkeypatch):
    monkeypatch.setattr(
        main_module,
        "download_media",
        lambda media_id: (b"bytes-do-audio", "audio/ogg"),
    )
    monkeypatch.setattr(
        main_module,
        "transcribe_audio",
        lambda data, mime: "Qual o preço do caderno universitário?",
    )
    response = client.post("/webhook/whatsapp", json=_payload(_audio_message()))
    assert response.status_code == 200
    reply = response.json()["replies"][0]
    assert "R$ 24,90" in reply["reply"]
    assert reply["interpreted_text"] == "Qual o preço do caderno universitário?"

    conversations = client.get("/api/conversations").json()
    customer_messages = [
        m for m in conversations[0]["messages"] if m["role"] == "customer"
    ]
    assert customer_messages[0]["content"] == (
        "Qual o preço do caderno universitário?"
    )
    assert customer_messages[0]["source"] == "audio_transcrito"


def test_webhook_imagem_descrita_alimenta_resposta(client, monkeypatch):
    monkeypatch.setattr(
        main_module,
        "download_media",
        lambda media_id: (b"bytes-da-imagem", "image/jpeg"),
    )
    monkeypatch.setattr(
        main_module,
        "describe_image",
        lambda data, mime, caption="": (
            "Um caderno universitário de 10 matérias sobre a mesa."
        ),
    )
    message = _image_message(caption="Qual o preço disso?")
    response = client.post("/webhook/whatsapp", json=_payload(message))
    assert response.status_code == 200
    reply = response.json()["replies"][0]
    assert reply["message_type"] == "image"
    assert "R$ 24,90" in reply["reply"]

    conversations = client.get("/api/conversations").json()
    customer_messages = [
        m for m in conversations[0]["messages"] if m["role"] == "customer"
    ]
    assert customer_messages[0]["source"] == "imagem_descrita"
    assert "Qual o preço disso?" in customer_messages[0]["content"]


def test_webhook_falha_de_midia_nunca_retorna_500(client, monkeypatch):
    def explode(media_id):
        raise RuntimeError("Graph API fora do ar")

    monkeypatch.setattr(main_module, "download_media", explode)
    response = client.post("/webhook/whatsapp", json=_payload(_image_message()))
    # Erro interno no processamento não vira 5xx para a Meta.
    assert response.status_code == 200

    # Transcrição vazia também cai no fallback pedindo texto.
    monkeypatch.setattr(
        main_module, "download_media", lambda media_id: (b"x", "audio/ogg")
    )
    monkeypatch.setattr(main_module, "transcribe_audio", lambda data, mime: None)
    response = client.post(
        "/webhook/whatsapp",
        json=_payload(_audio_message(customer_id="5534999991111")),
    )
    assert response.status_code == 200
    assert "texto" in response.json()["replies"][0]["reply"]


def test_transcricao_usa_endpoint_e_modelo_configuravel(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "chave-de-teste")
    monkeypatch.delenv("OPENAI_TRANSCRIPTION_MODEL", raising=False)
    captured = {}

    class FakeResponse:
        def raise_for_status(self):
            pass

        def json(self):
            return {"text": "  Vocês abrem no sábado?  "}

    def fake_post(url, **kwargs):
        captured["url"] = url
        captured.update(kwargs)
        return FakeResponse()

    monkeypatch.setattr(media_module.httpx, "post", fake_post)
    assert media_module.transcribe_audio(b"audio", "audio/ogg") == (
        "Vocês abrem no sábado?"
    )
    assert captured["url"].endswith("/audio/transcriptions")
    assert captured["data"]["model"] == "whisper-large-v3-turbo"
    assert captured["files"]["file"][0] == "audio.ogg"


def test_descricao_imagem_usa_modelo_de_visao_padrao(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "chave-de-teste")
    monkeypatch.delenv("OPENAI_VISION_MODEL", raising=False)
    captured = {}

    class FakeResponse:
        def raise_for_status(self):
            pass

        def json(self):
            return {"choices": [{"message": {"content": "Um caderno."}}]}

    def fake_post(url, **kwargs):
        captured["url"] = url
        captured.update(kwargs)
        return FakeResponse()

    monkeypatch.setattr(media_module.httpx, "post", fake_post)
    assert media_module.describe_image(b"img", "image/jpeg") == "Um caderno."
    assert captured["url"].endswith("/chat/completions")
    assert captured["json"]["model"] == "qwen/qwen3.8-27b"
    content = captured["json"]["messages"][0]["content"]
    assert content[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")


def test_midia_sem_chave_retorna_none(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert media_module.transcribe_audio(b"audio", "audio/ogg") is None
    assert media_module.describe_image(b"img", "image/jpeg") is None
