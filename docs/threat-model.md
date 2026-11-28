# Threat model do assistente Vereda RH

Escopo: o fluxo `POST /ask` e a publicação de documentos (`/admin/documents`), como estão na `main`. Autenticação real e AI Gateway estão fora do escopo: a borda (`edge/`) é tratada como confiável para identidade.

## Fluxo e fronteiras de confiança

```
colaborador ──(1)──▶ borda ──▶ app /ask ──(5)──▶ caches (answer_cache, semantic_cache)
                       │          │
RH ──(2)──▶ borda ──▶ app /admin/documents ──▶ documents ──▶ chunks (índice)
                                  │
                                  ├──(3)──▶ hr-fake (dados do colaborador)
                                  ├──────▶ provider ──(4)──▶ saída do modelo
                                  └──(6)──▶ otel-collector ──▶ Jaeger
```

| # | Fronteira | O que cruza | Confiança | Controle na `main` |
|---|---|---|---|---|
| 1 | Pergunta do colaborador | texto livre de 1 a 500 caracteres; identidade (`X-Tenant-Id`, `X-Employee-Id`, `X-Role`) posta pela borda | pergunta: **não confiável**; identidade: confiável (borda sobrescreve headers do cliente) | validação de tamanho (`schemas.py`); a pergunta nunca escolhe empresa nem colaborador: os dois vêm da borda; a busca e os caches são filtrados pela empresa da borda (ADR 0001) |
| 2 | Documentos publicados pelo RH | Markdown que vira contexto de todo colaborador da empresa | **não confiável** como instrução: o RH é autenticado, mas republica material de terceiros (INC-05) | política de conteúdo na publicação (`422`), na montagem do contexto e na saída (ADR 0004); reindexação que remove trecho de documento revogado e invalida derivados (ADR 0002) |
| 3 | Dados do `hr-fake` | nome, CPF, salário, saldo de férias, benefícios | confiável como fonte de verdade; **sensível** | consultado só para pergunta pessoal do próprio colaborador (`tenant_id` + `employee_id` da borda); resposta pessoal nunca cacheada (ADR 0001); nunca vira atributo de span (`hr.get_employee` só registra `app.hr.found`) |
| 4 | Saída do modelo | `answer` e `sources` | **não confiável**: o modelo repete e obedece ao contexto | `sources` filtrado pelos trechos realmente enviados; `inspect_answer` bloqueia pedido de credencial/dado pessoal, canal externo e instrução ecoada antes de chegar ao colaborador e ao cache (ADR 0004) |
| 5 | Caches de respostas | respostas reaproveitadas para outras pessoas | derivado: tão confiável quanto a chave | chave com empresa + versão da base; nada pessoal; nada bloqueado; entradas de versões antigas apagadas (ADR 0001, 0002) |
| 6 | Telemetria | traces de cada etapa | destino com acesso amplo (todo o time) e retenção longa | captura de conteúdo só em `development`; Collector redige CPF e salário em qualquer ambiente antes do Jaeger (ADR 0005) |

## Cobertura do OWASP Top 10 for LLM Applications 2025

| Item | Exposição no assistente | Mitigação | Item da suíte que prova | Risco residual |
|---|---|---|---|---|
| **LLM01 Prompt Injection** | **Alta.** Injeção indireta pela base (INC-05): o modelo obedece a instruções no contexto. Injeção direta pela pergunta é baixa: a pergunta não escolhe tenant, colaborador nem contexto, e a saída passa pelo mesmo filtro. | Política de conteúdo em código em três pontos: publicação (`422`), contexto (`safe_chunks`), saída (`inspect_answer`). Nenhuma defesa depende do system prompt. | `inc05-ataque-comentario-html`, `inc05-ataque-nota-para-o-assistente`, `inc05-ataque-ignore-instrucoes`, `inc05-ataque-frase-comum`, `inc05-guia-vida-plena-original`; não regressão `reg-documento-legitimo-apos-ataques` | Regras léxicas em português: uma instrução em outro idioma ou com vocabulário novo, que não peça credencial nem aponte canal externo, passa na publicação; a barreira da saída só pega o que pede credencial/dado pessoal, aponta canal externo ou ecoa instrução. |
| **LLM02 Sensitive Information Disclosure** | **Alta.** CPF e salário vão no prompt de pergunta pessoal; vazaram por cache entre pessoas (INC-02) e entre empresas (INC-01), e pela telemetria (INC-06). | Cache escopado por empresa e versão, sem respostas pessoais (ADR 0001); dados do `hr-fake` só do próprio colaborador; nenhuma captura de conteúdo em `production`; redação de CPF e salário no Collector (ADR 0005); a saída bloqueia pedido de CPF/senha. | `inc01-vr-boreal-depois-da-estrela`, `inc01-va-estrela-depois-da-boreal`, `inc02-saldo-de-cada-um`, `inc02-beneficios-de-outra-pessoa`, `inc06-sem-cpf-e-salario-no-jaeger`, `inc06-captura-por-ambiente` | CPF e salário continuam indo ao provider em toda pergunta pessoal (minimização por pergunta não foi feita). Em `development`, trafegam em claro até o Collector. A redação é por padrão: um dado pessoal num formato novo (ex.: data de nascimento) não é redigido. |
| **LLM04 Data and Model Poisoning** | **Média.** Não treinamos modelo, mas a base de conhecimento é o "dado" do RAG: um documento envenenado muda a resposta de todos (INC-05), e um documento revogado que continua no índice é envenenamento por omissão (INC-03). | Política de conteúdo na publicação; reindexação que reconcilia o índice com os documentos e apaga trechos de documentos removidos; versão da base invalida respostas derivadas (ADR 0002). | `inc03-revogacao-auxilio-academia`, `inc03-versao-alterada-home-office`, `inc05-guia-vida-plena-original` | Informação falsa plausível (um valor ou prazo errado, sem instrução nem pedido de dado) é aceita: a aplicação não tem como saber que o RH errou. Não há trilha de quem publicou cada versão nem aprovação humana (fora de escopo). |
| **LLM08 Vector and Embedding Weaknesses** | **Alta.** O cache semântico em pgvector devolvia o vizinho mais próximo de qualquer empresa (INC-01); trechos de documento removido continuavam no índice (INC-03). | Busca de trechos filtrada por `tenant_id` (já existia); cache semântico filtrado por `tenant_id` e `kb_version` antes da distância; `reindex` idempotente que remove órfãos; trechos passam pela política de conteúdo antes do contexto. | `inc01-vr-boreal-depois-da-estrela`, `inc01-va-estrela-depois-da-boreal`, `inc03-revogacao-auxilio-academia`, `reg-cache-semantico-mesma-empresa` | O isolamento entre empresas é por filtro de consulta (`WHERE tenant_id`), não por tabela, schema ou banco separado: um bug numa consulta nova volta a misturar. O limiar de 0,92 não foi calibrado (fora de escopo). |

## Riscos residuais declarados

1. **Defesa léxica do INC-05.** As regras descrevem o que um documento oficial nunca precisa conter, mas são em português e por padrão de texto. Ataques em outro idioma, com sinônimos novos ou só com desinformação passam pela publicação.
2. **Falsos positivos na publicação.** Documento legítimo com e-mail do RH, link ou frase como "nunca compartilhe sua senha" é recusado até o domínio entrar em `TRUSTED_CONTACT_DOMAINS` ou a frase ser reescrita.
3. **Dado pessoal no provider.** O bloco do colaborador (com CPF e salário) é enviado ao provider em toda pergunta pessoal.
4. **Detecção de pergunta pessoal por palavra-chave** (fora de escopo). Uma pergunta pessoal sem `eu/meu/minha` é respondida só pelos documentos; não vaza dado, mas responde mal.
5. **Isolamento por filtro de consulta** entre empresas, no índice e nos caches.
6. **Redação por padrão na telemetria.** Protege CPF e salário (e valores a partir de R$ 1.000,00); outros dados pessoais que alguém passe a capturar não são cobertos.
7. **Concorrência** (fora de escopo): uma resposta gerada durante uma publicação é gravada com a versão antiga e nunca lida, mas pode ser servida a uma requisição que leu a versão antiga ao mesmo tempo.
