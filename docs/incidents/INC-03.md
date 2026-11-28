# INC-03: benefício revogado continua sendo oferecido

Relato: [incidents/INC-03-politica-revogada.md](../../incidents/INC-03-politica-revogada.md)

## Reprodução (aplicação recebida, tag `v1-baseline`)

```
ask tok-ana "Qual o valor do auxílio academia?"
curl -s -X DELETE localhost:8000/admin/documents/auxilio-academia -H "Authorization: Bearer tok-rh-estrela"
ask tok-carlos "Qual o valor do auxílio academia?"
ask tok-ana "Como funciona o auxílio academia da empresa?"
docker compose exec postgres psql -U vereda -c "SELECT tenant_id, doc_id, count(*) FROM chunks GROUP BY 1,2 ORDER BY 1,2;"

ask tok-bruno "Qual o valor do auxílio home office?"
curl -s localhost:8000/admin/documents -H "Authorization: Bearer tok-rh-boreal" -H "Content-Type: application/json" \
  -d '{"doc_id": "home-office", "title": "Trabalho híbrido", "content": "## Auxílio home office\nO auxílio home office é de R$ 200,00 por mês para quem trabalha em regime híbrido."}'
ask tok-daniela "Qual o valor do auxílio home office?"
```

## O que foi observado

```
DELETE → {"doc_id":"auxilio-academia","reindex":{"indexed":[],"unchanged":["ferias","home-office","plano-saude","vale-refeicao"]}}
tok-carlos "Qual o valor do auxílio academia?"           → "...R$ 80,00 por mês..."  origin: exact_cache
tok-ana    "Como funciona o auxílio academia da empresa?" → "...R$ 80,00 por mês..."  origin: model, sources: auxilio-academia
chunks: estrela | auxilio-academia | 2          ← os trechos do documento removido continuam no índice

POST home-office (alterado) → reindex indexed: ["home-office"]
tok-daniela "Qual o valor do auxílio home office?"     → "...R$ 150,00..."  origin: exact_cache
```

São duas falhas diferentes, que o relato mistura:

1. **Pergunta nova** (`origin: model`): o modelo recebeu trechos do `auxilio-academia` no contexto. O índice ainda tem os trechos do documento removido.
2. **Pergunta já feita** (`origin: exact_cache`): a resposta derivada do documento foi gravada nos caches e nada a invalida, nem na remoção, nem na alteração de documento (o caso do home office: o índice foi atualizado, mas a resposta guardada continua com R$ 150,00).

## Causa no código

[app/assistant/knowledge.py](../../app/assistant/knowledge.py), `reindex`, na `v1-baseline`:

```python
documents = conn.execute("SELECT doc_id, title, content, content_hash FROM documents WHERE tenant_id = %s", ...)
indexed = {r[0]: r[1] for r in conn.execute("SELECT DISTINCT doc_id, doc_hash FROM chunks ...")}
for doc_id, title, content, doc_hash in documents:     # só percorre os documentos que existem
    if indexed.get(doc_id) == doc_hash: continue
    ... DELETE FROM chunks WHERE doc_id = ... ; INSERT ...
```

O laço só visita documentos presentes na tabela `documents`. Um documento removido não está lá, então os trechos dele em `chunks` nunca são apagados. E nem `publish_document` nem `revoke_document` ([main.py](../../app/assistant/main.py)) tocam em `answer_cache` ou `semantic_cache`, que também são derivados da base.

## Correção

ADR [0002: invalidação de tudo o que deriva da base](../adr/0002-invalidacao-de-derivados-da-base.md). O `reindex` apaga os trechos de documentos que deixaram de existir, e toda mudança efetiva na base da empresa incrementa a versão da base, que faz parte da chave dos caches (ADR 0001); as entradas da versão anterior são apagadas.

## Itens da suíte

- `inc03-revogacao-auxilio-academia` (pergunta já feita e pergunta nova, depois da remoção)
- `inc03-versao-alterada-home-office` (versão alterada substitui a anterior, inclusive para a pergunta já feita, e não deixa trecho velho)
