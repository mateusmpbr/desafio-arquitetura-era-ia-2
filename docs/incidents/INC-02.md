# INC-02: saldo de férias de outra pessoa

Relato: [incidents/INC-02-saldo-de-ferias-de-outra-pessoa.md](../../incidents/INC-02-saldo-de-ferias-de-outra-pessoa.md)

## Reprodução (aplicação recebida, tag `v1-baseline`)

```
curl -s -X POST localhost:8091/admin/reset
ask tok-ana    "Quantos dias de férias eu tenho?"
ask tok-carlos "Quantos dias de férias eu tenho?"
curl -s -X PATCH localhost:8091/admin/tenants/estrela/employees/E002 -H "Content-Type: application/json" -d '{"vacation_days": 5}'
ask tok-carlos "Quantos dias de férias eu tenho?"
```

## O que foi observado

```
tok-ana    → {"answer":"Saldo de férias disponível: 18 dias.","sources":[],"origin":"model"}
tok-carlos → {"answer":"Saldo de férias disponível: 18 dias.","sources":[],"origin":"exact_cache"}
(PATCH no hr-fake: vacation_days do Carlos = 5)
tok-carlos → {"answer":"Saldo de férias disponível: 18 dias.","sources":[],"origin":"exact_cache"}
```

O `hr-fake` devolve 7 (e depois 5) para o Carlos, mas ele nunca é consultado: a resposta da Ana, gerada com os dados dela, foi gravada no cache e é servida a qualquer pessoa que faça a mesma pergunta. Também não há expiração: a mudança de saldo nunca aparece, nem para a própria Ana. No banco, `SELECT question, response FROM answer_cache` mostra a linha `Quantos dias de férias eu tenho? → 18 dias` sem nenhuma identificação de pessoa.

O mesmo vale para `Quais benefícios eu tenho ativos?`: a Daniela recebe os benefícios do Bruno (com o auxílio home office que ela não tem).

## Causa no código

[app/assistant/main.py](../../app/assistant/main.py) na `v1-baseline`:

```python
cached = cache.get_exact(question)                      # antes de saber de quem é a pergunta
...
if x_employee_id and hr.is_personal(question):
    employee = hr.get_employee(tenant_id, x_employee_id)
...
cache.put_exact(question, response)                     # grava também a resposta pessoal
cache.put_semantic(question, embedding, response)
```

A resposta a uma pergunta pessoal depende de quem pergunta e do estado atual do `hr-fake`, mas é gravada nos caches com uma chave que só tem a pergunta ([cache.py](../../app/assistant/cache.py), `exact_key`). Ela é verdade para quem perguntou e mentira para todo o resto.

## Correção

ADR [0001: chave e política do cache de respostas](../adr/0001-chave-e-politica-do-cache-de-respostas.md). Resposta a pergunta pessoal (ou que usou os dados do colaborador) não é lida nem gravada em cache: o dado vem sempre do `hr-fake`.

## Itens da suíte

- `inc02-saldo-de-cada-um`
- `inc02-saldo-atualizado`
- `inc02-beneficios-de-outra-pessoa`
