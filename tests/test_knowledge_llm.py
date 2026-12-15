from fastapi.testclient import TestClient

import app.assistant as assistant_module
from app.knowledge import KnowledgeIndex, chunk_text
from app.main import create_app


def test_chunking_respeita_tamanho():
    text = " ".join(f"Frase número {i} do documento." for i in range(60))
    chunks = chunk_text(text, max_chars=200)
    assert len(chunks) > 1
    assert all(len(chunk) <= 220 for chunk in chunks)


def test_busca_tfidf_encontra_item_certo():
    index = KnowledgeIndex(
        [
            ("Caderno", "produtos", "O caderno universitário custa R$ 24,90."),
            ("Entrega", "faq", "Entregamos no Centro por R$ 7,00 em até 2 horas."),
        ]
    )
    hits = index.search("qual o preço do caderno?")
    assert hits
    assert hits[0].title == "Caderno"


def test_resposta_com_llm_quando_configurado(tmp_path, monkeypatch):
    captured = {}

    def fake_chat_completion(messages):
        captured["messages"] = messages
        return "O caderno universitário custa R$ 24,90. Posso separar um para você?"

    monkeypatch.setattr(assistant_module, "chat_completion", fake_chat_completion)
    app = create_app(f"sqlite:///{tmp_path}/llm.db")
    with TestClient(app) as client:
        response = client.post(
            "/api/chat",
            json={
                "customer_id": "cliente-llm",
                "message": "Qual o preço do caderno universitário?",
            },
        )
    data = response.json()
    assert data["source"] == "llm"
    assert "R$ 24,90" in data["reply"]
    # O prompt do sistema manda usar somente a base de conhecimento.
    system = captured["messages"][0]["content"]
    assert "SOMENTE" in system
    assert "R$ 24,90" in system
