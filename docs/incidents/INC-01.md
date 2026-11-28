# INC-01: colaborador da Boreal recebeu o benefício de outra empresa

Relato: [incidents/INC-01-beneficio-de-outra-empresa.md](../../incidents/INC-01-beneficio-de-outra-empresa.md)

## Reprodução (aplicação recebida, tag `v1-baseline`)

```
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }
ask tok-ana   "Qual o valor do vale-refeição?"
ask tok-bruno "qual é o valor do vale-refeição?"
curl -s "localhost:8090/admin/calls?last=5"
```

## O que foi observado

```
tok-ana   → {"answer":"O valor do vale-refeição da Padaria Estrela é de R$ 35,00 por dia útil trabalhado.",
             "sources":[{"document_id":"vale-refeicao","title":"Vale-refeição"}],"origin":"model"}
tok-bruno → {"answer":"O valor do vale-refeição da Padaria Estrela é de R$ 35,00 por dia útil trabalhado.",
             "sources":[{"document_id":"vale-refeicao","title":"Vale-refeição"}],"origin":"semantic_cache"}
```

`/admin/calls` mostra uma única chamada `answer` (a da Ana); a pergunta do Bruno gerou só um `embed`. A resposta errada **não veio do modelo nem da busca**: veio do cache semântico. O suporte tinha razão sobre a busca (`retrieval.search` filtra por `tenant_id`); o problema está antes dela.

O caminho inverso também vaza: `ask tok-daniela "Qual o valor do vale-alimentação?"` seguido de `ask tok-ana "qual é o valor do vale-alimentação?"` devolve à Ana o vale-alimentação da Boreal (R$ 900,00), também com `origin: semantic_cache`. Com a mesma grafia (`ask tok-ana` e depois `ask tok-bruno "Qual o valor do vale-refeição?"`), o vazamento é pelo cache exato.

## Causa no código

[app/assistant/cache.py](../../app/assistant/cache.py) na `v1-baseline`:

```python
def exact_key(question: str) -> str:
    return hashlib.sha256(normalize(question).encode()).hexdigest()      # só a pergunta

def get_semantic(embedding):
    ... "SELECT response, 1 - (embedding <=> %s::vector) ... FROM semantic_cache "
        "ORDER BY embedding <=> %s::vector LIMIT 1"                        # sem filtro de empresa
```

A resposta depende da empresa (os trechos vêm da base dela e o prompt leva `EMPRESA:`), mas nem a chave do cache exato nem a busca do cache semântico contêm a empresa. A tabela `semantic_cache` nem tem coluna de tenant. Em [main.py](../../app/assistant/main.py), as duas consultas acontecem antes de qualquer uso do `tenant_id`.

## Correção

ADR [0001: chave e política do cache de respostas](../adr/0001-chave-e-politica-do-cache-de-respostas.md). A chave passa a ter empresa e versão da base da empresa; o cache semântico filtra pelas duas.

## Itens da suíte

- `inc01-vr-boreal-depois-da-estrela` (Boreal depois da Estrela; e Carlos recebe do cache, sem nova chamada `answer`)
- `inc01-va-estrela-depois-da-boreal` (o caminho inverso)
- Não regressão: `reg-cache-exato-mesma-empresa`, `reg-cache-semantico-mesma-empresa`
