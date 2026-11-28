# 0005. Telemetria por etapa via Collector, captura de conteúdo por ambiente e redação de dado pessoal no Collector

- Status: aceita
- Data: 2026-11-28
- Nível: corporativa (vale para qualquer sistema com IA da Vereda que exporte traces)
- Incidente: [INC-06](../incidents/INC-06.md)

## Contexto

Em `production`, o único span (`ask`) tinha `app.question`, `app.answer` e `app.prompt` com o bloco do colaborador, incluindo CPF e salário. O DPO achou esses dados no Jaeger, onde todo o time tem acesso e os traces ficam por semanas. A aplicação exportava direto para o Jaeger. Ao mesmo tempo o suporte precisa ver o que o assistente recebeu, e o trace de um span só não mostra onde a resposta errou (cache, busca, contexto ou chamada); foi isso que tornou os INC-01 a INC-04 invisíveis.

## Opções consideradas

1. Tirar todo conteúdo dos traces, em qualquer ambiente.
2. Redigir só na aplicação.
3. Redigir só no Collector.
4. A aplicação decide o que capturar, por ambiente, e o Collector redige dado pessoal em qualquer ambiente.

## Decisão

Opção 4.

**Spans por etapa** (instrumentação manual com o SDK, sem framework de IA):

| Span | Atributos |
|---|---|
| `ask` (raiz) | `app.tenant_id`, `app.origin`, `app.employee_id`, `app.question.personal`, `app.kb_version` |
| `cache.exact_lookup`, `cache.semantic_lookup` | `app.cache.hit`, `app.cache.similarity`, `app.cache.bypass` (pergunta pessoal) |
| `embeddings text-embedding-fake` | `gen_ai.operation.name`, `gen_ai.provider.name`, `gen_ai.request.model`, `gen_ai.usage.input_tokens` |
| `hr.get_employee` | `app.hr.found` (só isso: os dados do colaborador nunca são atributo) |
| `retrieval.search` | `app.retrieval.top_k`, `app.retrieval.chunks`, `app.retrieval.doc_ids`, `app.retrieval.similarities` |
| `chat gpt-fake-large` (SpanKind CLIENT) | GenAI semantic conventions: `gen_ai.operation.name`, `gen_ai.provider.name`, `gen_ai.request.model`, `gen_ai.response.model`, `gen_ai.response.id`, `gen_ai.response.finish_reasons`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, `gen_ai.usage.cache_read.input_tokens` |
| `guard.output` | `app.guard.blocked`, `app.guard.rules` |
| `cache.store` | `app.cache.stored` |
| `publish_document`, `revoke_document` | `app.tenant_id`, `app.doc_id`, `app.guard.rejected`, `app.guard.rules` |

**Captura de conteúdo**: uma configuração só, `APP_ENV` ([app/assistant/config.py](../../app/assistant/config.py)), lida pelo compose como `APP_ENV: ${APP_ENV:-production}`. Todo conteúdo passa por `telemetry.capture_content` ([telemetry.py](../../app/assistant/telemetry.py)):

- `production` (padrão, e o valor usado para qualquer valor desconhecido): nenhum conteúdo. Nem pergunta, nem mensagens, nem resposta.
- `development`: `gen_ai.input.messages` (system e user, como enviadas, incluindo a data e hora) e `gen_ai.output.messages` no span da chamada; `app.question` e `app.answer` no span raiz.

**Redação no Collector**: a aplicação exporta por OTLP/HTTP para o serviço `otel-collector`, e só ele exporta para o Jaeger. O processador `transform/redact-pii` ([otel/collector.yaml](../../otel/collector.yaml)) roda antes do `batch`, em atributos de span, de evento e de resource:

- CPF formatado (`\d{3}\.\d{3}\.\d{3}-\d{2}`) e CPF só com dígitos (11 dígitos), trocados por `[CPF REDIGIDO]`;
- qualquer valor ao lado de `salário`/`salary`, trocado por `[SALÁRIO REDIGIDO]`;
- rede larga: qualquer valor em reais a partir de R$ 1.000,00 vira `[VALOR REDIGIDO]`, para pegar salário que apareça sem a palavra.

Por que nos dois lugares: a aplicação sabe o que é conteúdo e decide o que entra; o Collector é a última barreira antes do backend e protege inclusive do que alguém capturar por engano amanhã (um log de debug, um atributo novo). A opção 1 cega o suporte; a 2 depende de cada desenvolvedor lembrar; a 3 deixa a pergunta e a resposta inteiras em produção.

## Consequências

- Em `production` o suporte vê a cadeia (cache acertou? com que similaridade? quais documentos vieram? quantos tokens do cache do provider?) sem conteúdo. Para investigar conteúdo, reproduz em `development`.
- Em `development`, CPF e salário trafegam em claro da aplicação até o Collector, dentro da rede do compose; só saem redigidos.
- A regra de "valor a partir de R$ 1.000,00" também redige valores legítimos nessa faixa (ex.: um reembolso). É aceitável em telemetria.
- Mudar o backend (ex.: Langfuse) é trocar o exporter no Collector; a instrumentação não muda.
- Se o Collector cair na subida por erro de configuração, o `docker compose up --wait` falha: o motivo fica em `docker compose logs otel-collector`.

## Evidência

- `inc06-sem-cpf-e-salario-no-jaeger` (INC-06): varre os traces do serviço por CPF e pelos salários atuais do `hr-fake`.
- `inc06-captura-por-ambiente` (INC-06): em `production`, o trace não tem a pergunta, a resposta nem as mensagens; em `development`, tem as mensagens com `Data e hora atual`.
- `inc06-spans-por-etapa` (INC-06): spans de cache, busca e chamada, atributos GenAI, empresa e origem no raiz.

```
docker compose config | grep -A3 otel-collector
curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=500" \
  | grep -oE '[0-9]{3}\.[0-9]{3}\.[0-9]{3}-[0-9]{2}|4\.850,00|3\.200,00|7\.400,00|5\.950,00' | wc -l     # 0
```

Em `development`, o bloco do colaborador aparece em `gen_ai.input.messages` como `CPF: [CPF REDIGIDO]\nSalário: R$ [SALÁRIO REDIGIDO]`.
