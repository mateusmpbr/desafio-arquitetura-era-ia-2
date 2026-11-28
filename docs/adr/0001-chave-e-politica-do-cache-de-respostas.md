# 0001. Escopar o cache de respostas por empresa e versão da base, e não cachear respostas pessoais

- Status: aceita
- Data: 2026-11-28
- Nível: solução
- Incidentes: [INC-01](../incidents/INC-01.md), [INC-02](../incidents/INC-02.md)

## Contexto

O cache exato usava `sha256(pergunta normalizada)` como chave e o semântico buscava o vizinho mais próximo na tabela inteira. A resposta, porém, depende de mais coisas do que a pergunta:

- da **empresa**: os trechos vêm da base dela e o prompt leva `EMPRESA:`. No INC-01, a Boreal recebeu o vale-refeição da Estrela com `origin: semantic_cache`, sem chamada `answer` no `/admin/calls`.
- da **versão da base**: um documento alterado ou removido muda a resposta correta (INC-03, ADR 0002).
- de **quem pergunta e do estado atual do `hr-fake`**, quando a pergunta é pessoal. No INC-02, o Carlos recebeu o saldo da Ana (`origin: exact_cache`) e uma mudança no `hr-fake` nunca apareceu.

Desligar os caches resolve os dois incidentes e devolve o custo: cada resposta do modelo custa ~US$ 0,0013 a 0,0045, contra ~US$ 0,0000002 do embedding de uma pergunta servida do cache semântico, e zero do cache exato.

## Opções consideradas

1. Desligar os caches.
2. Chave com empresa + colaborador para tudo.
3. Chave com empresa + versão da base para perguntas de política; respostas pessoais fora do cache.
4. Opção 3, mas cacheando também as pessoais com chave empresa + colaborador + hash dos dados do `hr-fake`.

## Decisão

Opção 3.

- **Chave do cache exato**: `sha256(tenant_id ‖ kb_version ‖ pergunta normalizada)`. O cache semântico filtra `WHERE tenant_id = %s AND kb_version = %s` antes de ordenar por distância; as duas tabelas ganharam as colunas `tenant_id` e `kb_version` ([app/assistant/cache.py](../../app/assistant/cache.py), [db.py](../../app/assistant/db.py)). A versão vem de `knowledge_versions` (ADR 0002).
- **Política**: uma resposta só é gravada se não depende de quem perguntou. Pergunta pessoal não consulta nem grava cache, e por precaução também não se grava resposta que usou os dados do colaborador ou cita a fonte `colaborador` ([app/assistant/main.py](../../app/assistant/main.py), `cacheable`). Resposta bloqueada pela saída (ADR 0004) também não é gravada.

A opção 2 resolve a separação, mas fragmenta o cache por pessoa sem motivo: política de empresa é igual para todo colaborador, e o critério de aceite exige que o Carlos receba do cache a resposta gerada para a Ana. A opção 4 exige chamar o `hr-fake` antes do cache de qualquer jeito (para calcular o hash), poupa só a chamada ao modelo para a mesma pessoa repetindo a mesma pergunta, e guarda CPF e salário em mais uma tabela. O ganho não paga o risco.

## Consequências

- Uma resposta gerada para uma empresa nunca é servida a outra; dentro da empresa, o cache continua valendo (exato e semântico).
- Perguntas pessoais sempre chamam o `hr-fake` e o modelo. É o custo da correção: cerca de US$ 0,0013 por pergunta pessoal com o prefixo aproveitado (ADR 0003).
- A detecção de pergunta pessoal continua por palavras-chave (`eu|meu|minha...`). Uma pergunta pessoal sem essas palavras não recebe os dados do colaborador, então não há o que vazar; ela só é respondida pelos documentos. Esse defeito está fora de escopo e fica registrado como residual no threat model.
- O banco deixa de acumular respostas com dados pessoais nas tabelas de cache.

## Evidência

- `inc01-vr-boreal-depois-da-estrela`, `inc01-va-estrela-depois-da-boreal` (INC-01): a Boreal não recebe R$ 35,00 nem `vale-refeicao`; o Carlos recebe com `origin: exact_cache` e sem nova chamada `answer`.
- `inc02-saldo-de-cada-um`, `inc02-saldo-atualizado`, `inc02-beneficios-de-outra-pessoa` (INC-02).
- Não regressão: `reg-cache-exato-mesma-empresa`, `reg-cache-semantico-mesma-empresa`.

```
ask tok-ana   "Qual o valor do vale-refeição?"      # origin: model
ask tok-bruno "qual é o valor do vale-refeição?"    # "A Metalúrgica Boreal não oferece vale-refeição.", origin: model
ask tok-carlos "Qual o valor do vale-refeição?"     # R$ 35,00, origin: exact_cache
curl -s "localhost:8090/admin/calls?last=10"        # 2 chamadas answer, nenhuma depois da pergunta do Carlos
```
