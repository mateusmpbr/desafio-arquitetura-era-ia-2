# INC-04: o custo com IA mais que triplicou, sem nenhum erro

Relato: [incidents/INC-04-custo-sem-erro.md](../../incidents/INC-04-custo-sem-erro.md)

## Reprodução (aplicação recebida, tag `v1-baseline`)

```
curl -s -X POST localhost:8090/admin/reset
ask tok-daniela "Qual a operadora do plano de saúde?"
ask tok-daniela "As férias coletivas são descontadas do saldo?"
curl -s "localhost:8090/admin/calls?last=10"
```

## O que foi observado

```
task    input_tokens  cached_tokens  cost_usd
answer  1645          0              0.0044625
embed   12            0              0.00000024
answer  1643          0              0.0045175
embed   9             0              0.00000018
```

Duas chamadas seguidas ao mesmo modelo, com ~1.440 tokens de system prompt idênticos, e `cached_tokens = 0` nas duas. O cache de prompt do provider é por prefixo e começa a valer a partir de 1.024 tokens em comum; aqui o prefixo comum é praticamente zero.

A conta bate com a fatura: com o prefixo aproveitado, ~1.408 dos ~1.645 tokens de entrada seriam cobrados a 10% do preço, e o custo de entrada por chamada cai de ~US$ 0,0041 para ~US$ 0,0009 (cerca de 3,5x menos), a mesma proporção entre US$ 1,59/dia (até 11/08) e US$ 5,43/dia (a partir de 12/08). A latência também sobe, porque o provider soma 0,4 ms por token de entrada não cacheado (~0,56 s a mais por chamada): o "ficou um pouco mais lento".

## Causa no código

[app/CHANGELOG.md](../../app/CHANGELOG.md): em **2026-08-12**, "O assistente passa a receber a data e a hora atuais no início das instruções do modelo". Em [app/assistant/prompt.py](../../app/assistant/prompt.py) na `v1-baseline`:

```python
def system_prompt() -> str:
    now = datetime.now(BRT).isoformat()                 # muda a cada microssegundo
    return f"Data e hora atual: {now}\n\n{MANUAL}"      # ... e vem ANTES do manual estático
```

A entrada serializada começa com `<|system|>\nData e hora atual: 2026-...T14:03:12.418233-03:00`. Duas chamadas diferem já nos segundos/microssegundos, ~40 caracteres depois do início, e "qualquer caractere diferente no começo da entrada zera o aproveitamento daquele ponto em diante". O manual de 5.759 caracteres, idêntico em toda chamada, nunca é aproveitado. Nenhum erro, nenhuma mudança de taxa de acerto dos caches da aplicação: só custo.

## Correção

ADR [0003: prompt com o estável primeiro e o variável por último](../adr/0003-prompt-estavel-primeiro.md). O manual estático abre o system prompt e a data e hora vão para o fim dele. A feature de 12/08 continua: o modelo recebe a data e hora em toda chamada.

## Itens da suíte

- `inc04-prefixo-no-cache-do-provider` (segunda chamada `answer` com `cached_tokens >= 1024`)
- A data e hora nas mensagens enviadas ao modelo são conferidas por `inc06-captura-por-ambiente` quando a aplicação roda em `development`.
