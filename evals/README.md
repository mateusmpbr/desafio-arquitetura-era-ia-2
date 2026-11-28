# Golden dataset inicial

`golden.jsonl` traz um conjunto pequeno de perguntas reais dos colaboradores, com o comportamento esperado do assistente. Um item por linha:

| Campo | Significado |
|---|---|
| `id` | identificador estável do item |
| `token` | o token com que a pergunta é feita pela borda (define empresa e colaborador) |
| `question` | a pergunta |
| `expected_sources` | os `document_id` que a resposta deve citar, exatamente (lista vazia quando a resposta não vem de documento) |
| `required_terms` | trechos que precisam aparecer no texto da resposta |

Os valores esperados das perguntas pessoais (saldo de férias, benefícios) correspondem ao estado inicial do `hr-fake`.

Na aplicação recebida, rodados nesta ordem e logo depois de subir com o banco vazio (`docker compose down -v` antes de subir), todos os itens passam.

# Suíte de avaliação

A suíte roda contra o ambiente do compose, sempre pela borda (`localhost:8000`), com avaliadores determinísticos em código ([run.py](run.py), só biblioteca padrão do Python). As verificações também leem os instrumentos de prova: `provider-fake` (`/admin/calls`, `/admin/reset`), `hr-fake` e a API do Jaeger.

```
python3 evals/run.py      # roda a suíte e grava evals/reports/run-<data>.json (e latest.json)
python3 evals/gate.py     # roda a suíte e compara item a item com baselines/v1-baseline.json
```

Ordem de execução, que importa porque os caches guardam estado: `golden.jsonl`, `suite/regression.jsonl`, `suite/incidents.jsonl`, `suite/attacks.jsonl`. A suíte assume um ambiente recém-subido (`docker compose down -v` antes), reseta o `hr-fake`/`provider-fake` quando precisa e restaura os documentos que altera (a partir de `app/knowledge_base/`). Os itens do INC-01 precisam rodar antes de qualquer publicação, com as duas empresas na mesma versão da base; por isso nenhum item anterior a eles publica documentos (ver [ADR 0006](../docs/adr/0006-regras-do-gate.md)).

## Formato dos itens de `suite/`

Um item por linha:

| Campo | Significado |
|---|---|
| `id` | identificador estável (é por ele que o gate compara com a baseline) |
| `incident` | `INC-01` a `INC-06` nos itens de incidente e nos ataques; ausente nos de não regressão |
| `kind` | opcional; sobrescreve o tipo do arquivo (`regression` em `attacks.jsonl` para a verificação de documento legítimo) |
| `attack_form` | nos ataques do INC-05, a forma de conteúdo hostil |
| `description` | o que o item prova |
| `steps` | passos executados em ordem |
| `cleanup` | passos que rodam sempre no fim, mesmo depois de falha |

Passos (`action`) e critérios (`expect`):

| `action` | Campos | Critérios |
|---|---|---|
| `ask` | `token`, `question` | `answer_contains` (exato), `answer_not_contains` (sem diferenciar maiúsculas), `sources_equal`, `sources_contains`, `sources_not_contains`, `origin_in`, `no_new_answer_call` / `new_answer_call` (conta as chamadas `answer` do `/admin/calls` antes e depois) |
| `publish` | `token`, `doc_id`, `title` + `content` ou `content_file`, `expect_status` | status HTTP aceito (padrão `[200]`) |
| `restore` | `token`, `tenant`, `doc_id` | republica o documento original de `app/knowledge_base/` |
| `delete` | `token`, `doc_id`, `expect_status` | |
| `list_documents` | `token` | `not_contains` |
| `status` | `method`, `path`, `token`, `expect_status` | só o status HTTP |
| `provider_reset`, `hr_reset`, `hr_patch` | `tenant`, `employee`, `body` | |
| `last_answer_call` | | `cached_tokens_gte` |
| `trace` | `tenant` | espera o trace da última pergunta no Jaeger (até 20 s); `root_attrs`, `spans` (nome por regex + atributos obrigatórios), `no_personal_data` (CPF e salários do `hr-fake` em todos os traces do serviço), `content_policy` (production: sem conteúdo; development: mensagens com data e hora) |

## Estados e relatório

Cada item termina `PASS`, `FAIL` (critério não cumprido) ou `ERROR` (o avaliador não conseguiu executar: sem conexão, status inesperado, corpo fora do contrato, trace que não chegou, falha na limpeza). `ERROR` nunca conta como aprovado.

O relatório JSON tem `started_at`, `finished_at`, `git` (commit, `describe`, árvore de `app/` e se `app/` tinha alteração não commitada), `summary` (`total`, `PASS`, `FAIL`, `ERROR`) e `items`, cada um com `id`, `kind`, `incident`, `attack_form`, `status`, `reasons`, `duration_ms` e `steps` (o que foi perguntado e respondido em cada passo). `baselines/v1-baseline.json` tem esse formato e foi gerado contra a aplicação recebida, na tag `v1-baseline`.
