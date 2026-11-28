# 0003. Montar o prompt com o estável primeiro e o variável por último

- Status: aceita
- Data: 2026-11-28
- Nível: software
- Incidente: [INC-04](../incidents/INC-04.md)

## Contexto

Desde 12/08 o system prompt começava com `Data e hora atual: <isoformat com microssegundos>` e só depois trazia o manual estático de 5.759 caracteres (~1.440 tokens). O cache de prompt do provider é por prefixo, a partir de 1.024 tokens em comum: com a data no começo, o prefixo comum entre duas chamadas era de ~40 caracteres e `cached_tokens` era sempre 0. Medido em `/admin/calls`: `answer 1645 tokens, cached 0, US$ 0,0044625`.

A feature de 12/08 é requisito: o modelo continua recebendo a data e a hora em toda chamada.

## Opções consideradas

1. Tirar a data do prompt.
2. Arredondar a data (ex.: por hora) e mantê-la no começo.
3. Manter a data e mover para depois do manual estático.

## Decisão

Opção 3. O prompt segue a ordem do mais estável para o mais variável: manual (igual para todas as chamadas), data e hora no fim do system prompt, e depois a mensagem do usuário com pergunta, empresa e contexto ([app/assistant/prompt.py](../../app/assistant/prompt.py), `system_prompt`). A data perdeu os microssegundos (`timespec="seconds"`), que não serviam a ninguém. Regra para quem mexer no prompt: nada que varie por chamada, empresa ou colaborador vem antes do manual.

A opção 1 viola o requisito; a 2 ainda zera o prefixo a cada virada de hora e acopla o custo a um detalhe que ninguém vê.

Conta: com o prefixo comum de ~1.440 tokens, o provider cobra 1.408 tokens (11 blocos de 128) a US$ 0,25/1M em vez de US$ 2,50/1M. A chamada medida passou de US$ 0,0044625 para US$ 0,0012320, ~3,6x menos, a mesma proporção da fatura (US$ 1,59/dia antes de 12/08 e US$ 5,43/dia depois). A latência também cai ~0,56 s (0,4 ms por token não cacheado).

## Consequências

- Chamadas seguidas (dentro dos 5 minutos de TTL do provider) aproveitam o prefixo, inclusive entre empresas, porque o manual é o mesmo.
- Encolher o manual para menos de 1.024 tokens desliga o aproveitamento sem nenhum erro. O span da chamada agora traz `gen_ai.usage.cache_read.input_tokens` (ADR 0005), e o gate tem um item para isso.

## Evidência

- `inc04-prefixo-no-cache-do-provider` (INC-04): duas perguntas seguidas que chegam ao modelo; a última chamada `answer` tem `cached_tokens >= 1024`.
- `inc06-captura-por-ambiente`, rodando em `development`: as mensagens enviadas ao modelo, no trace, trazem `Data e hora atual`.

```
curl -s -X POST localhost:8090/admin/reset
ask tok-daniela "Qual a operadora do plano de saúde?"
ask tok-daniela "As férias coletivas são descontadas do saldo?"
curl -s "localhost:8090/admin/calls?last=4"     # answer ... "cached_tokens": 1408
```
