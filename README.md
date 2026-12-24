---
title: Assistente de WhatsApp com IA
emoji: 💬
colorFrom: green
colorTo: blue
sdk: docker
app_port: 7860
pinned: false
---

# Assistente de atendimento no WhatsApp com IA

Assistente de atendimento para pequenos negócios que responde clientes no
WhatsApp usando **somente as informações cadastradas pelo negócio** (preços,
horários, entrega, formas de pagamento e perguntas frequentes) e transfere a
conversa para um atendente humano quando o cliente pede, quando o assunto está
fora da base ou quando a confiança da busca é baixa.

Feito para ser demonstrável sem número real de WhatsApp e sem chaves pagas:
a página de demonstração simula a conversa como se você fosse cliente de uma
loja fictícia, e o webhook já segue o formato oficial da WhatsApp Cloud API
(Meta) para conectar um número de verdade quando quiser.

**Demo ao vivo:** <https://assistente-whatsapp-ia-production.up.railway.app/>
(loja fictícia de exemplo; o painel de gestão fica em `/admin`)

![Conversa na demonstração: pergunta sobre preço respondida com a fonte citada](docs/screenshots/conversa.jpg)

## O que funciona hoje

- **Base de conhecimento editável via API**: dados da empresa (nome, descrição,
  horários, endereço, telefone) e itens de produtos/serviços/FAQ com preço.
  Vem com uma loja de exemplo (Papelaria Horizonte, fictícia) para a demo
  funcionar de cara.
- **Busca por similaridade TF-IDF própria** (sem dependência pesada nem custo
  de embeddings), com chunking, remoção de acentos/stopwords e sinônimos de
  atendimento ("abre" → horário de funcionamento, "preço" → custa/valor).
- **Resposta fundamentada**: com LLM configurado (Groq ou qualquer API
  compatível com OpenAI), o modelo responde só com base nos trechos
  recuperados; sem chave, um fallback extrativo responde com o trecho mais
  relevante. Nunca inventa preço ou prazo.
- **Histórico por cliente** e **handoff para humano**: cliente pede atendente,
  assunto fora da base ou baixa confiança marcam a conversa como
  `human`; a equipe pode listar conversas, assumir, responder ao cliente
  pelo painel e devolver ao assistente.
- **Webhook no formato da WhatsApp Cloud API**: verificação
  (`hub.mode`/`hub.verify_token`/`hub.challenge`) e recebimento de mensagens
  de **texto, áudio e imagem** no formato oficial. Áudio é transcrito
  (Whisper via API compatível com OpenAI) e imagem é descrita com OCR por
  modelo de visão; o texto interpretado entra no motor do assistente e fica
  marcado no histórico (`audio_transcrito` / `imagem_descrita`). Baixar a
  mídia exige `WHATSAPP_TOKEN`; sem token, sem chave de IA ou em qualquer
  falha de mídia, o assistente pede o texto de forma educada — o webhook
  nunca retorna erro 5xx (a Meta reenviaria o evento). O envio de volta só
  acontece com `WHATSAPP_TOKEN` e `WHATSAPP_PHONE_NUMBER_ID` configurados;
  sem eles, a resposta é registrada no log (modo demonstração).
- **Página de demonstração** em `/` e `/demo`: chat estilo WhatsApp, em
  português, responsivo, com botões de perguntas frequentes e aviso de
  cold start do plano gratuito.
- **Gestão protegida por JWT**: empresa, base de conhecimento e conversas
  só com token de administrador (login em `POST /api/auth/login`); demo
  pública e webhook do WhatsApp continuam abertos.
- **Painel web de gestão em `/admin`**: tela de login e, depois de entrar,
  editar/adicionar/remover itens da base, editar os dados da empresa e
  acompanhar as conversas com histórico, assumindo ou devolvendo cada uma
  ao assistente — sem precisar usar a API na mão. HTML/JS puro servido pelo
  FastAPI, token guardado só na sessão do navegador.
- **Resposta manual pelo painel**: na conversa aberta, a equipe escreve e
  envia a resposta ao cliente. A mensagem fica registrada no histórico como
  atendente humano (`resposta_manual`) e a conversa fica com a equipe até
  ser devolvida ao assistente. Com `WHATSAPP_TOKEN` e
  `WHATSAPP_PHONE_NUMBER_ID` configurados, a resposta sai de verdade pela
  Cloud API; sem eles, fica só no histórico e a API avisa com
  `delivered: false` (o painel mostra o aviso na tela).

## Arquitetura

```
Cliente (WhatsApp real ou demo)
        │
        ▼
POST /webhook/whatsapp ─┐  áudio → transcrição · imagem → descrição/OCR
POST /api/chat (demo) ──┴─► (app/media.py) ─► Motor do assistente (app/assistant.py)
                              │ 1. detecta pedido de humano / saudação
                              │ 2. busca TF-IDF na base (app/knowledge.py)
                              │ 3. responde via LLM fundamentado (app/llm.py)
                              │    ou fallback extrativo sem chave
                              │ 4. baixa confiança → handoff para humano
                              ▼
                        Banco (SQLite ou PostgreSQL)
                        empresa · base de conhecimento
                        conversas · mensagens
                              │
                              ▼
                        Envio pela Cloud API (app/whatsapp.py)
                        apenas se token + phone_number_id existirem
```

Stack: Python 3.12, FastAPI, SQLAlchemy, SQLite por padrão e PostgreSQL via
`DATABASE_URL`, pytest. LLM opcional via `OPENAI_API_KEY` /
`OPENAI_BASE_URL` / `OPENAI_MODEL` (padrão: Groq, `openai/gpt-oss-120b`).

### Fluxo de uma conversa

1. A mensagem entra pelo webhook da WhatsApp Cloud API
   (`POST /webhook/whatsapp`) ou pela página de demonstração
   (`POST /api/chat`). Áudio é transcrito e imagem é descrita com OCR
   antes de seguir; texto vai direto.
2. O motor detecta saudação e pedido explícito de atendente humano.
   Pediu humano, a conversa já nasce marcada para a equipe.
3. Para o resto, a busca TF-IDF procura na base de conhecimento editável
   (dados da empresa e itens de produtos/serviços/FAQ cadastrados pelo
   negócio no painel `/admin`, protegido por JWT).
4. Com trechos relevantes, a resposta é gerada **só a partir deles** —
   via LLM quando há chave configurada, ou pelo fallback extrativo sem
   chave — e cita as fontes usadas. Preço e prazo nunca são inventados:
   se não está na base, não entra na resposta.
5. Assunto fora da base ou confiança baixa na busca geram **handoff**:
   a conversa passa para a equipe, que assume pelo painel, responde ao
   cliente (resposta manual registrada no histórico) e devolve ao
   assistente quando quiser.
6. Toda a conversa fica salva com histórico por cliente, incluindo a
   origem de cada mensagem (texto, áudio transcrito, imagem descrita,
   resposta manual).

### Testes e CI

São 36 testes automatizados com pytest, cobrindo o motor do assistente,
a busca na base, o handoff, a autenticação JWT, o webhook (texto, áudio e
imagem) e o painel de gestão. O GitHub Actions roda a suíte completa a
cada push e pull request (`.github/workflows/ci.yml`).

## Como rodar localmente

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Abra <http://localhost:8000/demo> e converse com a loja de exemplo.
O painel de gestão fica em <http://localhost:8000/admin> (login do
administrador configurado abaixo).
Documentação interativa da API em <http://localhost:8000/docs>.

Para usar os endpoints de gestão localmente, defina o administrador e o
segredo do JWT antes de subir o servidor:

```bash
export ADMIN_USERNAME=admin
export ADMIN_PASSWORD_HASH="$(python -c "from app.auth import hash_password; print(hash_password('sua-senha'))")"
export JWT_SECRET_KEY="$(python -c "import secrets; print(secrets.token_urlsafe(32))")"
uvicorn app.main:app --reload
```

Sem essas variáveis, a gestão responde `503` (fechada por padrão) e a demo
continua funcionando. Em vez do hash, `ADMIN_PASSWORD` aceita a senha em
texto (comparação segura), mas o hash PBKDF2 é a forma recomendada.

Testes:

```bash
python -m pytest -v
```

Com LLM (opcional), copie `.env.example` para `.env`, preencha
`OPENAI_API_KEY` e exporte as variáveis antes de subir o servidor. Sem a
chave, o assistente usa o fallback extrativo e a demo continua funcionando.

## Endpoints principais

| Método | Rota | Descrição |
| --- | --- | --- |
| GET | `/` ou `/demo` | Página de demonstração |
| GET | `/admin` | Painel web de gestão (login JWT) |
| GET | `/health` | Saúde do serviço |
| POST | `/api/chat` | Simula mensagem de cliente (demo) |
| GET | `/webhook/whatsapp` | Verificação do webhook da Meta |
| POST | `/webhook/whatsapp` | Recebe mensagens de texto, áudio e imagem da Cloud API |
| POST | `/api/auth/login` | Login do administrador, retorna JWT |
| GET/PUT | `/api/business` | Dados da empresa 🔒 |
| GET/POST | `/api/knowledge` | Lista / cadastra itens da base 🔒 |
| PUT/DELETE | `/api/knowledge/{id}` | Edita / remove item da base 🔒 |
| GET | `/api/conversations` | Lista conversas com histórico 🔒 |
| GET | `/api/conversations/{id}` | Uma conversa com histórico 🔒 |
| POST | `/api/conversations/{id}/handoff` | Equipe assume a conversa 🔒 |
| POST | `/api/conversations/{id}/resume` | Devolve a conversa ao assistente 🔒 |
| POST | `/api/conversations/{id}/reply` | Equipe responde ao cliente 🔒 |

> 🔒 = exige JWT de administrador: faça login em `POST /api/auth/login`
> com `{"username": "...", "password": "..."}` e envie o token retornado
> no header `Authorization: Bearer <token>`. Sem token (ou com token
> inválido/expirado), a resposta é `401`. A demo pública (`/`, `/demo`,
> `/api/chat`) e o webhook do WhatsApp não pedem token.
>
> A resposta manual é `POST /api/conversations/{id}/reply` com
> `{"message": "..."}` e retorna a mensagem registrada, o status da
> conversa e `delivered`: `true` só quando a mensagem saiu pela WhatsApp
> Cloud API (token + phone number ID configurados); sem envio real,
> `delivered: false` e a mensagem fica apenas no histórico.

## Variáveis de ambiente

| Variável | Obrigatória | Descrição |
| --- | --- | --- |
| `DATABASE_URL` | Não | SQLite local por padrão; PostgreSQL em produção |
| `ADMIN_USERNAME` | Para gestão | Usuário do administrador |
| `ADMIN_PASSWORD_HASH` | Para gestão | Hash PBKDF2 da senha (`salt$hash_hex`), forma recomendada |
| `ADMIN_PASSWORD` | Alternativa ao hash | Senha em texto, comparada com `compare_digest` |
| `JWT_SECRET_KEY` | Para gestão | Segredo que assina os tokens JWT (HS256) |
| `JWT_EXPIRE_MINUTES` | Não | Validade do token; padrão 720 (12 horas) |
| `OPENAI_API_KEY` | Não | Chave do LLM; sem ela, fallback extrativo |
| `OPENAI_BASE_URL` | Não | Padrão: `https://api.groq.com/openai/v1` |
| `OPENAI_MODEL` | Não | Padrão: `openai/gpt-oss-120b` |
| `OPENAI_TRANSCRIPTION_MODEL` | Não | Modelo de transcrição de áudio; padrão `whisper-large-v3-turbo` |
| `OPENAI_VISION_MODEL` | Não | Modelo de visão para imagem/OCR; padrão `qwen/qwen3.8-27b` |
| `WHATSAPP_VERIFY_TOKEN` | Para webhook real | Token inventado por você, cadastrado também na Meta |
| `WHATSAPP_TOKEN` | Para envio real | Token de acesso da Cloud API |
| `WHATSAPP_PHONE_NUMBER_ID` | Para envio real | ID do número no painel da Meta |

Nunca coloque chaves no código nem no repositório: use o painel do provedor
de deploy (Render, etc.) ou um arquivo `.env` local fora do Git.

## Como conectar um número real de WhatsApp

1. Crie um app em [developers.facebook.com](https://developers.facebook.com)
   e adicione o produto **WhatsApp** (WhatsApp Cloud API).
2. No painel do app, copie o **Phone number ID** e gere um **token de acesso**
   (para produção, crie um usuário de sistema com token permanente).
3. Faça deploy desta API em uma URL pública HTTPS (o `render.yaml` já está
   pronto para o plano gratuito do Render) e configure as variáveis
   `WHATSAPP_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID` e `WHATSAPP_VERIFY_TOKEN`.
4. No painel da Meta, em WhatsApp → Configuração, cadastre a URL do webhook
   `https://SEU-DOMINIO/webhook/whatsapp`, informe o mesmo
   `WHATSAPP_VERIFY_TOKEN` e assine o campo **messages**.
5. Envie uma mensagem para o número de teste da Meta (ou para o seu número
   comercial verificado) e confira a resposta automática — vale texto,
   áudio e foto. Acompanhe as conversas no painel `/admin` (ou em
   `GET /api/conversations`).

Observações da plataforma: fora da janela de 24 horas desde a última mensagem
do cliente, a Meta exige templates aprovados para iniciar conversa; este MVP
responde dentro da janela, que é o caso típico de atendimento receptivo.

## Deploy no Hugging Face Spaces (gratuito, sem cartão)

O `Dockerfile` já está no formato esperado pelo Spaces (porta 7860, usuário
não-root, SQLite da demo em `/tmp`) e o front matter no topo deste README
configura o Space (`sdk: docker`, `app_port: 7860`). Para publicar: crie um
Space em <https://huggingface.co/new-space> com SDK **Docker** e hardware
**CPU Basic** (gratuito), e envie os arquivos deste repositório para o
repositório do Space (ele tem Git próprio). Variáveis opcionais em
Settings → Variables and secrets: `ADMIN_USERNAME`,
`ADMIN_PASSWORD_HASH` e `JWT_SECRET_KEY` (para a gestão), `OPENAI_API_KEY`
(sem ela, fallback extrativo) e, para número real, `WHATSAPP_TOKEN`,
`WHATSAPP_PHONE_NUMBER_ID` e `WHATSAPP_VERIFY_TOKEN`. O Space gratuito
hiberna após cerca de 48h sem visitas; a primeira abertura depois disso
demora um pouco (cold start). O banco SQLite é efêmero: a loja de exemplo
é recriada a cada inicialização.

## Deploy no Render (plano gratuito)

O `render.yaml` cria o serviço web gratuito e um PostgreSQL gratuito, com
`healthCheckPath: /health`. Depois do deploy, preencha no painel as variáveis
marcadas como `sync: false` (`ADMIN_USERNAME`, `ADMIN_PASSWORD_HASH`,
`JWT_SECRET_KEY`, `OPENAI_API_KEY`, `WHATSAPP_VERIFY_TOKEN` e,
se for usar número real, `WHATSAPP_TOKEN` e `WHATSAPP_PHONE_NUMBER_ID`).
O plano gratuito hiberna sem uso: a primeira resposta pode levar cerca de
50 segundos (cold start), como avisa a página de demonstração.

## Limitações honestas deste MVP

- Busca TF-IDF: ótima para bases pequenas/médias; bases grandes ou perguntas
  muito parafraseadas se beneficiariam de embeddings vetoriais.
- Documentos, vídeos e figurinhas do WhatsApp ainda são ignorados pelo
  webhook (texto, áudio e imagem são interpretados).
- Sem templates de mensagem da Meta (conversa iniciada pela empresa).

## Roadmap

- Embeddings vetoriais opcionais para bases maiores.
- Documentos do WhatsApp com OCR no atendimento.
- Catálogo estruturado (produtos com estoque) e fechamento de pedido.
- Métricas: taxa de resolução automática, tempo de primeira resposta, handoffs.

## Licença

MIT — Gabriel Gama de Sousa Rezende.
