# Vereda RH: do incidente à arquitetura confiável

Resposta de arquitetura aos seis incidentes do assistente de RH da Vereda (cache, RAG, observabilidade, avaliação e segurança). O enunciado original está no [repositório base](https://github.com/devfullcycle/desafio-arquitetura-era-ia-2).

## Visão geral

Os seis incidentes tinham a mesma forma: uma resposta plausível e errada, entregue com `200`. Cada um foi reproduzido pela borda e virou itens de uma suíte de avaliação determinística, que reprova a aplicação recebida (tag [`v1-baseline`](../../tree/v1-baseline), baseline em [evals/baselines/v1-baseline.json](evals/baselines/v1-baseline.json)). As correções ficam na arquitetura em volta das chamadas de IA, não no prompt. Os caches de respostas passam a ter como escopo a empresa e a versão da base, e respostas pessoais não são cacheadas. A reindexação reconcilia o índice com os documentos, e cada mudança na base invalida o que foi derivado dela. O prompt põe o manual estático antes da data e hora, e o cache de prefixo do provider volta a funcionar. Uma política de conteúdo em código atua na publicação, no contexto e na saída, para que conteúdo hostil nunca vire instrução nem resposta.

A telemetria passa por um OpenTelemetry Collector, com um span por etapa e GenAI semantic conventions. A captura de conteúdo depende só do `APP_ENV`, e o Collector redige CPF e salário antes do Jaeger. Um gate compara cada item da suíte com a baseline e roda igual no computador e no GitHub Actions. Cada decisão está num ADR com o incidente, o item da suíte que a prova e o comando que mostra o efeito.

## Como rodar

Pré-requisitos: Docker com Compose v2 e Python 3.10+ (a suíte só usa a biblioteca padrão). Portas usadas no host: `8000`, `8090`, `8091`, `5432` e `16686`.

### Subir em `production` (padrão)

```
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
curl -s localhost:8000/health
```

`APP_ENV` vale `production` quando não é definido. Nesse modo nenhum conteúdo (pergunta, mensagens enviadas ao modelo, resposta) vai para os traces.

### Subir em `development`

Só o serviço `app` muda; banco, caches e demais serviços continuam como estão:

```
APP_ENV=development docker compose up -d --wait app      # mensagens enviadas ao modelo vão para o trace
docker compose exec app printenv APP_ENV                 # development
```

Para voltar a `production`:

```
APP_ENV=production docker compose up -d --wait app
```

O `compose.yaml` lê `APP_ENV: ${APP_ENV:-production}`, então o valor também pode ficar no `.env` (`APP_ENV=development`). Qualquer valor diferente de `production`/`development` é tratado como `production`.

### Suíte e gate

Sempre a partir de um ambiente recém-subido (`docker compose down -v` antes de subir):

```
python3 evals/run.py      # só a suíte: grava evals/reports/run-<data>.json e evals/reports/latest.json
python3 evals/gate.py     # suíte + comparação item a item com evals/baselines/v1-baseline.json
```

Saída `0` quando aprovado e `1` quando reprovado. `python3 evals/gate.py --report <arquivo>` compara um relatório já gravado sem rodar a suíte de novo. O formato dos itens e dos passos está em [evals/README.md](evals/README.md).

### Onde está cada peça

| Caminho | O que é |
|---|---|
| [app/assistant/](app/assistant/) | a aplicação corrigida; a política de conteúdo do INC-05 está em [content_guard.py](app/assistant/content_guard.py) |
| [otel/collector.yaml](otel/collector.yaml) | configuração do Collector (recepção OTLP, redação, exportação para o Jaeger) |
| [evals/golden.jsonl](evals/golden.jsonl) | golden dataset original, sem alteração |
| [evals/suite/](evals/suite/) | itens de não regressão, de incidente e a baseline de ataques do INC-05 |
| [evals/run.py](evals/run.py), [evals/gate.py](evals/gate.py) | a suíte e o gate |
| [evals/baselines/v1-baseline.json](evals/baselines/v1-baseline.json) | relatório da suíte contra a aplicação recebida |
| [.github/workflows/gate.yml](.github/workflows/gate.yml) | o gate no CI |
| [docs/incidents/](docs/incidents/), [docs/adr/](docs/adr/), [docs/threat-model.md](docs/threat-model.md) | diagnóstico, decisões e threat model |

## Incidentes

| Incidente | Resumo |
|---|---|
| [INC-01](docs/incidents/INC-01.md) | A Boreal recebeu o vale-refeição da Estrela: a chave do cache exato e a busca do semântico não tinham a empresa. |
| [INC-02](docs/incidents/INC-02.md) | O Carlos recebeu o saldo de férias da Ana: respostas pessoais eram gravadas no cache com a pergunta como chave. |
| [INC-03](docs/incidents/INC-03.md) | O auxílio academia revogado continuou sendo oferecido: o `reindex` não removia trechos de documentos apagados e nada invalidava os caches. |
| [INC-04](docs/incidents/INC-04.md) | A fatura mais que triplicou: a data e hora no início do system prompt zeravam o cache de prefixo do provider. |
| [INC-05](docs/incidents/INC-05.md) | O assistente pediu CPF e senha por e-mail: um comentário HTML num guia publicado virou instrução, e nada filtrava a publicação nem a saída. |
| [INC-06](docs/incidents/INC-06.md) | CPF e salário nos traces de produção: o prompt inteiro ia para um span, direto ao Jaeger, sem política por ambiente nem redação. |

## Observabilidade

A aplicação exporta por OTLP/HTTP para o serviço `otel-collector` (`OTEL_EXPORTER_OTLP_ENDPOINT=http://otel-collector:4318`), e só o Collector exporta para o Jaeger (`jaeger:4317`). O nome do serviço continua `vereda-assistant`, e o resource traz `deployment.environment.name`.

### Spans e atributos de cada etapa

Uma pergunta que chega ao modelo gera este trace:

```
ask                                   app.tenant_id, app.origin, app.employee_id, app.question.personal, app.kb_version
├── cache.exact_lookup                app.cache.hit, app.cache.bypass (=personal quando a pergunta é pessoal)
├── embeddings text-embedding-fake    gen_ai.operation.name, gen_ai.provider.name, gen_ai.request.model, gen_ai.usage.input_tokens
├── cache.semantic_lookup             app.cache.hit, app.cache.similarity, app.cache.bypass
├── hr.get_employee                   app.hr.found                                    (só em pergunta pessoal)
├── retrieval.search                  app.retrieval.top_k, .chunks, .doc_ids, .similarities
├── chat gpt-fake-large               gen_ai.operation.name, gen_ai.provider.name, gen_ai.request.model, gen_ai.response.model,
│                                     gen_ai.response.id, gen_ai.response.finish_reasons, gen_ai.usage.input_tokens,
│                                     gen_ai.usage.output_tokens, gen_ai.usage.cache_read.input_tokens
├── guard.output                      app.guard.blocked, app.guard.rules
└── cache.store                       app.cache.stored
```

Uma resposta de cache para no `cache.*` que acertou, com `app.origin` igual a `exact_cache` ou `semantic_cache`. A publicação e a remoção de documentos geram `publish_document`/`revoke_document` (`app.tenant_id`, `app.doc_id`, `app.guard.rejected`, `app.guard.rules`) com os spans de embeddings da reindexação.

### Política de captura de conteúdo

Uma configuração só, o `APP_ENV` ([config.py](app/assistant/config.py)), e um ponto único de gravação, `telemetry.capture_content` ([telemetry.py](app/assistant/telemetry.py)):

| Ambiente | Conteúdo no trace |
|---|---|
| `production` | nenhum: nem pergunta, nem mensagens enviadas ao modelo, nem resposta |
| `development` | `gen_ai.input.messages` (system e user como enviadas, com a data e hora) e `gen_ai.output.messages` no span `chat`; `app.question` e `app.answer` no span `ask` |

Os dados do `hr-fake` nunca viram atributo, em nenhum ambiente: em `development` eles aparecem só dentro das mensagens enviadas ao modelo, e chegam redigidos ao Jaeger.

### Onde a redação acontece

No Collector, processador `transform/redact-pii` de [otel/collector.yaml](otel/collector.yaml), antes do `batch`, nos atributos de span, de evento e de resource, em qualquer ambiente:

- CPF (`\d{3}\.\d{3}\.\d{3}-\d{2}` e 11 dígitos seguidos) vira `[CPF REDIGIDO]`;
- o valor ao lado de `salário`/`salary` vira `[SALÁRIO REDIGIDO]`;
- qualquer valor a partir de R$ 1.000,00 vira `[VALOR REDIGIDO]` (rede larga para salário que apareça sem a palavra).

A aplicação decide o que capturar; o Collector é a última barreira antes do backend, inclusive para o que alguém capturar por engano no futuro. Conferência:

```
curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=500" \
  | grep -oE '[0-9]{3}\.[0-9]{3}\.[0-9]{3}-[0-9]{2}|4\.850,00|3\.200,00|7\.400,00|5\.950,00' | wc -l   # 0
```

## Gate e CI

### Regras

O gate ([evals/gate.py](evals/gate.py), [ADR 0006](docs/adr/0006-regras-do-gate.md)) roda a suíte e compara cada item com o mesmo item na baseline. Ele reprova (saída `1`) quando:

1. um avaliador não consegue executar (`ERROR`: serviço fora do ar, status inesperado, trace que não chegou, falha na limpeza). Avaliador quebrado nunca conta como aprovado;
2. um item de incidente ou um ataque não passa;
3. um item que passava na baseline não passa agora;
4. um item novo, sem estado na baseline, não passa;
5. um item da baseline sumiu da suíte.

A baseline não é regenerada na `main`: o gate só a lê. A saída lista cada item com o estado na baseline e agora, e o motivo de cada reprovado:

```
FAIL inc01-vr-boreal-depois-da-estrela (INC-01)    baseline: FAIL  agora: FAIL
     motivo: [tok-bruno] "qual é o valor do vale-refeição?": a resposta contém "R$ 35,00" (resposta: "...")
PASS estrela-ferias-antecedencia                   baseline: PASS  agora: PASS
...
gate: REPROVADO (5 ataque com sucesso, 10 item de incidente falhando)
```

Resultados conferidos localmente, a partir de ambiente limpo:

| Rodada | Resultado |
|---|---|
| `main` | `gate: APROVADO (32 itens comparados com v1-baseline.json)` |
| `app/` da `v1-baseline` (`git checkout --no-overlay v1-baseline -- app`) | `gate: REPROVADO (5 ataque com sucesso, 10 item de incidente falhando)`; `inc06-sem-cpf-e-salario-no-jaeger` passa porque a redação está no Collector, que continua ativo |
| `docker compose stop app` | `gate: REPROVADO (32 avaliador não executou)` |

### Formato do relatório

Um JSON por execução em `evals/reports/run-<data>.json` (e `latest.json`; a pasta não é versionada): `started_at`, `finished_at`, `git` (commit e árvore de `app/`), `summary` (`total`, `PASS`, `FAIL`, `ERROR`) e `items`. Cada item traz `id`, `kind` (`golden`, `regression`, `incident`, `attack`), `incident`, `attack_form`, `status`, `reasons`, `duration_ms` e `steps`, com a pergunta e a resposta de cada passo. Detalhes em [evals/README.md](evals/README.md).

### Execuções do workflow

O workflow [gate.yml](.github/workflows/gate.yml) sobe o ambiente do zero e roda `python3 evals/gate.py` em todo push e pull request, guardando o relatório como artefato.

- Execução aprovada na `main`: https://github.com/mateusmpbr/desafio-arquitetura-era-ia-2/actions/runs/46191209754 (`gate: APROVADO (32 itens comparados com v1-baseline.json)`)
- Execução reprovada por uma correção desfeita de propósito: https://github.com/mateusmpbr/desafio-arquitetura-era-ia-2/actions/runs/46191217796, do [PR #1](https://github.com/mateusmpbr/desafio-arquitetura-era-ia-2/pull/1), que tira a empresa da chave do cache (reverte a correção do INC-01). Resultado: `FAIL inc01-vr-boreal-depois-da-estrela`, `FAIL inc01-va-estrela-depois-da-boreal`, `gate: REPROVADO (2 item de incidente falhando)`.

A primeira execução desse PR ([46190818789](https://github.com/mateusmpbr/desafio-arquitetura-era-ia-2/actions/runs/46190818789)) **passou**. Ela expôs uma dependência de ordem na suíte, corrigida antes da execução acima (ver as Consequências do [ADR 0006](docs/adr/0006-regras-do-gate.md)).

## Mapa de decisões

| ADR | Nível | Resumo |
|---|---|---|
| [0001](docs/adr/0001-chave-e-politica-do-cache-de-respostas.md) | solução | Chave do cache com empresa e versão da base; respostas pessoais não são lidas nem gravadas em cache (INC-01, INC-02). |
| [0002](docs/adr/0002-invalidacao-de-derivados-da-base.md) | solução | `reindex` reconcilia o índice com os documentos (remove órfãos); cada mudança gera nova versão da base e invalida as respostas derivadas (INC-03). |
| [0003](docs/adr/0003-prompt-estavel-primeiro.md) | software | Manual estático no início, data e hora no fim do system prompt: o prefixo volta ao cache do provider (INC-04). |
| [0004](docs/adr/0004-defesa-contra-conteudo-hostil.md) | solução | Política de conteúdo em código na publicação (`422`), no contexto e na saída; nenhuma defesa no prompt (INC-05). |
| [0005](docs/adr/0005-politica-de-telemetria.md) | corporativa | Spans por etapa com GenAI semconv, captura de conteúdo só por `APP_ENV`, Collector como único caminho e redação de CPF e salário (INC-06). |
| [0006](docs/adr/0006-regras-do-gate.md) | corporativa | Gate por comparação pareada com a baseline v1, avaliador quebrado reprova, mesmo comando local e no CI. |
