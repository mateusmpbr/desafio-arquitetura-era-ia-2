# Changelog do assistente

## 2026-11-28
- Caches de respostas com escopo empresa + versão da base; respostas a perguntas pessoais não são cacheadas (INC-01, INC-02; ADR 0001).
- A reindexação remove trechos de documentos revogados, e toda mudança na base gera uma nova versão que invalida as respostas derivadas (INC-03; ADR 0002).
- A data e a hora vão para o fim do system prompt, depois do manual estático, e o prefixo volta a ser aproveitado pelo cache do provider (INC-04; ADR 0003).
- Política de conteúdo na publicação (`422` com o motivo), na montagem do contexto e na saída (INC-05; ADR 0004).
- Spans por etapa com GenAI semantic conventions, captura de conteúdo decidida pelo `APP_ENV` e exportação pelo OpenTelemetry Collector, que redige CPF e salário (INC-06; ADR 0005).

## 2026-08-12
- O assistente passa a receber a data e a hora atuais no início das instruções do modelo. Pedido do produto: responder perguntas que dependem do dia, como prazos de solicitação de férias.

## 2026-07-20
- Cache semântico de respostas no pgvector: perguntas parecidas reaproveitam uma resposta já gerada (similaridade mínima de 0,92). Objetivo: reduzir custo e tempo de resposta.

## 2026-07-01
- Cache exato de respostas: a mesma pergunta não chama o modelo de novo.

## 2026-06-10
- O RH de cada empresa publica e revoga documentos pelo painel (`/admin/documents`), com reindexação automática.

## 2026-05-15
- Traces enviados ao Jaeger com a pergunta, o prompt e a resposta, para facilitar o atendimento do suporte.

## 2026-05-02
- Lançamento do assistente para as duas primeiras empresas clientes: Padaria Estrela e Metalúrgica Boreal.
