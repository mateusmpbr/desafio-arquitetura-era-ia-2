# 0002. Versionar a base de cada empresa e invalidar tudo o que deriva dela

- Status: aceita
- Data: 2026-11-28
- Nível: solução
- Incidente: [INC-03](../incidents/INC-03.md)

## Contexto

O índice (`chunks`) e os caches de respostas são estado derivado dos documentos. No INC-03 os dois desatualizaram:

- `reindex` só percorria os documentos que existem; os trechos do `auxilio-academia` removido ficaram em `chunks` (2 linhas) e uma pergunta nova recebeu R$ 80,00 com `origin: model`.
- Nada invalidava os caches: a pergunta já feita recebeu R$ 80,00 com `origin: exact_cache`, e depois da nova versão do `home-office` a Daniela continuou recebendo R$ 150,00 do cache.

Uma mudança em um documento não afeta só as respostas que o citavam: publicar o `refeitorio-horario` muda a resposta certa de uma pergunta que antes tinha sido respondida com "Não encontrei".

## Opções consideradas

1. Apagar do cache só as respostas que citam o documento alterado.
2. TTL curto nos caches.
3. Versão da base por empresa na chave do cache, incrementada a cada mudança efetiva, e limpeza das entradas de versões anteriores.

## Decisão

Opção 3, junto com um `reindex` que reconcilia o índice com a tabela `documents`:

- **Índice**: `reindex` indexa os novos e alterados, pula os sem mudança (hash igual) e apaga os trechos de todo `doc_id` que não existe mais (`DELETE FROM chunks WHERE tenant_id = %s AND NOT (doc_id = ANY(...))`). Um documento alterado tem os trechos trocados numa transação. A operação é idempotente: rodar de novo sem mudança não altera nada. O resumo agora traz `removed` e `version` ([app/assistant/knowledge.py](../../app/assistant/knowledge.py)).
- **Derivados**: se houve indexação ou remoção, a tabela `knowledge_versions` incrementa a versão da empresa e `cache.purge_older_versions` apaga as respostas das versões anteriores. Como a versão está na chave (ADR 0001), uma resposta gerada com a base antiga não é mais encontrada, mesmo que a limpeza não rodasse ou que uma requisição em andamento grave depois dela com a versão antiga.

A opção 1 erra o caso do documento novo (e das respostas "Não encontrei"), e a opção 2 deixa uma janela em que o benefício revogado continua sendo oferecido. O custo da opção 3 é perder o cache inteiro da empresa a cada publicação, e o RH publica poucas vezes por dia.

## Consequências

- Remoção e alteração passam a valer na próxima pergunta, nova ou já feita.
- Cada publicação ou remoção esvazia o cache da empresa (e só dela). A taxa de acerto cai logo depois de publicar; vale vigiar se o RH começar a publicar em lote.
- Publicar um documento idêntico ao atual não muda a versão (hash igual), então não esvazia o cache.

## Evidência

- `inc03-revogacao-auxilio-academia` (INC-03): depois da remoção, a pergunta já feita (Carlos) e a nova (Ana) não devolvem R$ 80,00 nem citam o documento.
- `inc03-versao-alterada-home-office` (INC-03): R$ 200,00 para a pergunta já feita e para uma nova; a pergunta sobre a seção que sumiu (`2 dias por semana`) não volta.

```
curl -s -X DELETE localhost:8000/admin/documents/auxilio-academia -H "Authorization: Bearer tok-rh-estrela"
# {"doc_id":"auxilio-academia","reindex":{"indexed":[],"unchanged":[...],"removed":["auxilio-academia"],"version":2}}
docker compose exec postgres psql -U vereda -c "SELECT doc_id, count(*) FROM chunks WHERE tenant_id='estrela' GROUP BY 1;"
# auxilio-academia não aparece
```
