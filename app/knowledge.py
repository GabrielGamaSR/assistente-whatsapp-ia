"""Busca por similaridade TF-IDF própria, sem dependência pesada.

Mesma abordagem do projeto irmão (api-gestao-documentos): tokenização com
remoção de acentos e stopwords em português, vetores TF-IDF esparsos e
similaridade de cosseno. Suficiente para bases de conhecimento pequenas e
médias de pequenos negócios, sem custo de embeddings externos.
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass

STOPWORDS = {
    "a", "ao", "aos", "as", "com", "como", "da", "das", "de", "do", "dos",
    "e", "eh", "em", "eu", "foi", "isso", "ja", "me", "meu", "minha", "na",
    "nas", "no", "nos", "o", "os", "ou", "para", "pela", "pelo", "por",
    "pra", "qual", "quais", "quando", "que", "quem", "se", "sem", "ser",
    "seu", "sua", "tem", "tenho", "um", "uma", "uns", "umas", "vc", "voce",
    "voces", "ai", "ola", "oi", "bom", "boa", "dia", "tarde", "noite",
    "obrigado", "obrigada", "porque", "onde", "quanto", "quanta", "quantos",
    "quantas", "queria", "quero", "saber", "pode", "podem", "faz", "fazem",
}

# Sinônimos simples para perguntas comuns de atendimento encontrarem a base.
SYNONYMS = {
    "abre": "funcionamento horario aberto",
    "abrem": "funcionamento horario aberto",
    "aberto": "funcionamento horario",
    "fecha": "funcionamento horario fechado",
    "fecham": "funcionamento horario fechado",
    "horario": "funcionamento",
    "preco": "custa valor",
    "valor": "custa preco",
    "custa": "preco valor",
    "entregam": "entrega",
    "entrega": "entrega prazo",
    "pagamento": "pix cartao dinheiro",
    "pagar": "pagamento pix cartao",
    "troca": "trocar defeito",
    "trocar": "troca defeito",
}


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in text if not unicodedata.combining(ch))


def tokenize(text: str, expand_synonyms: bool = False) -> list[str]:
    tokens = re.findall(r"[a-z0-9]+", normalize(text))
    result: list[str] = []
    for token in tokens:
        if token in STOPWORDS or len(token) < 2:
            continue
        result.append(token)
        if expand_synonyms and token in SYNONYMS:
            result.extend(SYNONYMS[token].split())
    return result


def chunk_text(text: str, max_chars: int = 420) -> list[str]:
    """Divide o conteúdo em trechos por frases, respeitando um tamanho máximo."""
    sentences = re.split(r"(?<=[.!?])\s+", text.strip())
    chunks: list[str] = []
    current = ""
    for sentence in sentences:
        sentence = sentence.strip()
        if not sentence:
            continue
        if current and len(current) + len(sentence) + 1 > max_chars:
            chunks.append(current)
            current = sentence
        else:
            current = f"{current} {sentence}".strip()
    if current:
        chunks.append(current)
    return chunks or ([text.strip()] if text.strip() else [])


@dataclass
class SearchHit:
    title: str
    category: str
    text: str
    score: float


class KnowledgeIndex:
    """Índice TF-IDF reconstruído a cada consulta (base pequena, custo baixo)."""

    def __init__(self, documents: list[tuple[str, str, str]]) -> None:
        # documents: (título, categoria, texto)
        self.chunks: list[tuple[str, str, str]] = []
        for title, category, text in documents:
            for chunk in chunk_text(text):
                # Título e categoria entram no texto indexado para perguntas
                # como "qual o preço do caderno?" encontrarem o item certo.
                self.chunks.append((title, category, f"{title}. {chunk}"))
        self._build()

    def _build(self) -> None:
        self.doc_tokens = [tokenize(text) for _, _, text in self.chunks]
        total = len(self.doc_tokens)
        df: Counter[str] = Counter()
        for tokens in self.doc_tokens:
            df.update(set(tokens))
        self.idf = {
            term: math.log((total + 1) / (count + 1)) + 1.0
            for term, count in df.items()
        }
        self.doc_vectors = [self._vectorize(tokens) for tokens in self.doc_tokens]

    def _vectorize(self, tokens: list[str]) -> dict[str, float]:
        if not tokens:
            return {}
        counts = Counter(tokens)
        vector = {
            term: (count / len(tokens)) * self.idf.get(term, 1.0)
            for term, count in counts.items()
        }
        norm = math.sqrt(sum(value * value for value in vector.values()))
        if norm == 0:
            return {}
        return {term: value / norm for term, value in vector.items()}

    def search(self, query: str, top_k: int = 3) -> list[SearchHit]:
        query_vector = self._vectorize(tokenize(query, expand_synonyms=True))
        if not query_vector or not self.chunks:
            return []
        hits: list[SearchHit] = []
        for (title, category, text), doc_vector in zip(self.chunks, self.doc_vectors):
            score = sum(
                weight * doc_vector.get(term, 0.0)
                for term, weight in query_vector.items()
            )
            if score > 0:
                hits.append(SearchHit(title=title, category=category, text=text, score=score))
        hits.sort(key=lambda hit: hit.score, reverse=True)
        return hits[:top_k]
