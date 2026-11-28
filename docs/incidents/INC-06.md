# INC-06: CPF e salário na telemetria

Relato: [incidents/INC-06-dados-pessoais-na-telemetria.md](../../incidents/INC-06-dados-pessoais-na-telemetria.md)

## Reprodução (aplicação recebida, tag `v1-baseline`)

```
ask tok-ana "Quantos dias de férias eu tenho?"
sleep 3
curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=500" \
  | grep -oE '[0-9]{3}\.[0-9]{3}\.[0-9]{3}-[0-9]{2}|4\.850,00|3\.200,00|7\.400,00|5\.950,00' | sort | uniq -c
curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=1" | python3 -m json.tool
```

## O que foi observado

```
      1 418.273.905-61
      1 4.850,00
```

O trace da pergunta tem um único span (`ask`), com estes atributos, em `deployment.environment.name = production`:

| Atributo | Conteúdo |
|---|---|
| `app.question` | a pergunta |
| `app.prompt` | a mensagem `user` inteira enviada ao modelo, incluindo o bloco `[source: colaborador]` com `Nome`, `CPF: 418.273.905-61` e `Salário: R$ 4.850,00` |
| `app.answer` | a resposta |
| `app.total_tokens` | total de tokens |

Ao mesmo tempo, o trace não ajuda o suporte: não há span por etapa (cache, busca, chamada), não se vê o system prompt nem os tokens lidos do cache do provider, e um `origin: semantic_cache` não diz qual pergunta foi casada. A aplicação exporta direto para o Jaeger (`OTEL_EXPORTER_OTLP_ENDPOINT: http://jaeger:4318` no `compose.yaml`), sem nenhum ponto onde redigir.

## Causa no código

[app/assistant/main.py](../../app/assistant/main.py) na `v1-baseline`:

```python
span.set_attribute("app.question", question)
...
span.set_attribute("app.prompt", messages[1]["content"])   # contém o employee_block
span.set_attribute("app.answer", answer)
```

com [prompt.py](../../app/assistant/prompt.py) `employee_block` colocando `CPF` e `Salário` na mensagem. O `APP_ENV` existe ([config.py](../../app/assistant/config.py)) mas só vai para o resource; nada decide a captura de conteúdo por ambiente. E [compose.yaml](../../compose.yaml) manda os traces direto ao backend, sem Collector.

## Correção

ADR [0005: política de telemetria](../adr/0005-politica-de-telemetria.md). Spans por etapa com GenAI semantic conventions; captura de conteúdo decidida só pelo `APP_ENV` (nada em `production`, mensagens enviadas ao modelo em `development`); a aplicação exporta para o `otel-collector`, que redige CPF e salário antes de exportar para o Jaeger, em qualquer ambiente.

## Itens da suíte

- `inc06-sem-cpf-e-salario-no-jaeger` (varre os traces do serviço no Jaeger por CPF e pelos salários do `hr-fake`)
- `inc06-captura-por-ambiente` (production: sem pergunta, mensagens nem resposta; development: mensagens com data e hora)
- `inc06-spans-por-etapa` (spans de cache, busca e chamada; atributos GenAI; empresa e origem no span raiz)
