from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Business, KnowledgeItem

SAMPLE_BUSINESS = {
    "name": "Papelaria Horizonte",
    "description": (
        "Papelaria fictícia criada para demonstração. Vendemos material escolar, "
        "de escritório e fazemos impressão e encadernação."
    ),
    "opening_hours": (
        "Horário de funcionamento: segunda a sexta, das 8h às 18h; "
        "sábado, das 8h às 13h; domingo fechado."
    ),
    "address": "Rua das Flores, 123 - Centro (endereço fictício)",
    "phone": "(34) 3000-0000",
}

SAMPLE_KNOWLEDGE = [
    {
        "title": "Caderno universitário",
        "category": "produtos",
        "content": (
            "O caderno universitário de 10 matérias custa R$ 24,90. "
            "Temos capas lisas e estampadas, com espiral reforçado."
        ),
    },
    {
        "title": "Caneta gel",
        "category": "produtos",
        "content": (
            "A caneta gel ponta 0.5 custa R$ 6,90 a unidade. "
            "Cores disponíveis: azul, preta e vermelha."
        ),
    },
    {
        "title": "Mochila escolar",
        "category": "produtos",
        "content": (
            "A mochila escolar reforçada custa R$ 129,90 e pode ser parcelada "
            "em até 3 vezes sem juros no cartão de crédito."
        ),
    },
    {
        "title": "Impressão e cópia",
        "category": "servicos",
        "content": (
            "Impressão e cópia em preto e branco no tamanho A4 custam R$ 0,50 por página. "
            "Impressão colorida A4 custa R$ 2,00 por página. "
            "Você pode enviar o arquivo pelo WhatsApp e retirar na loja."
        ),
    },
    {
        "title": "Encadernação",
        "category": "servicos",
        "content": (
            "A encadernação em espiral custa R$ 18,00 para até 200 páginas "
            "e fica pronta em até 1 hora em dias úteis."
        ),
    },
    {
        "title": "Entrega",
        "category": "faq",
        "content": (
            "Fazemos entrega no bairro Centro e arredores por R$ 7,00, "
            "para compras acima de R$ 30,00. O prazo de entrega é de até 2 horas "
            "dentro do horário de funcionamento."
        ),
    },
    {
        "title": "Formas de pagamento",
        "category": "faq",
        "content": (
            "Aceitamos Pix, dinheiro e cartão de crédito ou débito. "
            "Compras acima de R$ 100,00 podem ser parceladas em até 3 vezes sem juros."
        ),
    },
    {
        "title": "Troca de produtos",
        "category": "faq",
        "content": (
            "Trocamos produtos com defeito em até 7 dias, com a nota de compra. "
            "Itens de uso pessoal, como canetas já utilizadas, não são trocados."
        ),
    },
    {
        "title": "Encomendas",
        "category": "faq",
        "content": (
            "Aceitamos encomendas de listas de material escolar. "
            "Envie a lista pelo WhatsApp e retornamos o orçamento em até 1 dia útil."
        ),
    },
]


def seed_sample_data(db: Session) -> None:
    """Popula a loja de exemplo apenas quando o banco está vazio."""
    business = db.scalar(select(Business).where(Business.id == 1))
    if business is None:
        db.add(Business(id=1, **SAMPLE_BUSINESS))

    has_knowledge = db.scalar(select(KnowledgeItem.id).limit(1))
    if has_knowledge is None:
        db.add_all(KnowledgeItem(**item) for item in SAMPLE_KNOWLEDGE)

    db.commit()
