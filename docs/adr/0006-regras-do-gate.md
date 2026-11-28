# 0006. Gate de qualidade por comparação pareada com a baseline, local e no CI

- Status: aceita
- Data: 2026-11-28
- Nível: corporativa (o mesmo modelo de gate vale para qualquer sistema com IA da Vereda)

## Contexto

Os seis incidentes responderam `200`. Um gate por média ("reprovar abaixo de 0,80") não diz o que piorou e deixa um item crítico quebrar enquanto a média sobe. Um avaliador que não roda (serviço fora do ar, trace que não chega) não pode virar aprovado por omissão. E a decisão é tomada no PR, então o gate tem que rodar lá, igual ao local.

## Opções consideradas

1. Limiar sobre a taxa de aprovação.
2. Exigir 100% dos itens passando.
3. Comparação pareada item a item com uma baseline congelada, com regras diferentes para itens de incidente e de não regressão.

## Decisão

Opção 3, em [evals/gate.py](../../evals/gate.py), sobre o relatório de [evals/run.py](../../evals/run.py).

Cada item termina `PASS`, `FAIL` (o avaliador rodou e um critério não foi cumprido) ou `ERROR` (o avaliador não conseguiu executar: sem conexão, status HTTP inesperado, corpo fora do contrato, trace que não chegou ao Jaeger em 20 s, exceção no próprio avaliador, falha na limpeza). O gate reprova (saída 1) quando:

1. qualquer item está `ERROR`: avaliador quebrado nunca conta como aprovado;
2. um item de incidente ou um ataque (`"incident": "INC-0N"`) não está `PASS`;
3. um item que estava `PASS` na baseline não está `PASS` agora;
4. um item sem estado na baseline (acrescentado depois da tag) não está `PASS`;
5. um item da baseline sumiu da suíte;
6. a baseline não pode ser lida ou a suíte não produziu nenhum item.

Um item sem incidente que já falhava na baseline e continua falhando não reprova (não há nenhum hoje). A saída lista cada item com o estado na baseline e agora, e o motivo de cada reprovado.

A baseline `evals/baselines/v1-baseline.json` é o relatório da suíte contra a aplicação recebida (tag `v1-baseline`, `app/` idêntico ao do repositório base) e não é regenerada na `main`: o gate só a lê.

O workflow [.github/workflows/gate.yml](../../.github/workflows/gate.yml) sobe o ambiente do zero (`docker compose up -d --build --wait`) e roda o mesmo comando em todo push e pull request, guardando o relatório como artefato.

A opção 1 aceitaria a volta de um incidente se outro item melhorasse; a opção 2 não separa "nunca funcionou" de "quebrou agora" para os itens de não regressão, e não diz qual item piorou em relação a quê.

## Consequências

- A suíte assume um ambiente recém-subido (`docker compose down -v` antes) e restaura os documentos e o `hr-fake` que altera. Rodar duas vezes seguidas no mesmo ambiente aprova na `main`, mas o resultado oficial é o de ambiente limpo, por um motivo que a primeira execução do CI expôs: o PR que tirava a empresa da chave do cache passou, porque àquela altura da suíte a Estrela já estava numa versão da base diferente da Boreal, e a versão na chave separava as empresas por acaso. Num ambiente recém-subido as duas estão na versão 1, como no roteiro do avaliador. Por isso os itens do INC-01 rodam antes de qualquer publicação, e o item que publica documento na Estrela (`reg-publicacao-legitima-estrela`) fica no fim. A ordem dos arquivos e dos itens faz parte da suíte.
- Itens novos exigem `PASS` desde o primeiro dia: não dá para acrescentar um item que falha e "deixar para depois".
- Uma mudança que altere de propósito o comportamento de um item da baseline exige mudar o item (com `id` novo) e justificar no PR, porque remover o id antigo reprova o gate.

## Evidência

- `python3 evals/gate.py` na `main` com ambiente limpo: `gate: APROVADO (32 itens ...)`.
- Com o `app/` da `v1-baseline`: `gate: REPROVADO (5 ataque com sucesso, 10 item de incidente falhando)`, listando os itens de incidente cuja correção está em `app/`. (`inc06-sem-cpf-e-salario-no-jaeger` passa nessa rodada porque a redação está no Collector, que fica ativo.)
- Com `docker compose stop app`: `gate: REPROVADO (32 avaliador não executou)`.
- Links das execuções no CI: ver a seção Gate e CI do [README](../../README.md).
