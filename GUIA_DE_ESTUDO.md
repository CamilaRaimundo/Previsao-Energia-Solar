# Guia de estudo da Energia Solar

Este é o projeto com dado real, e o que mais rende conversa em entrevista do
setor elétrico e de qualquer vaga de séries temporais. A pergunta-chave que
você vai saber responder: "o seu alvo mede o que você acha que mede?".

## Ordem de leitura

1. `src/energia_solar/infrastructure/ons.py`: download seguro e validação.
2. `src/energia_solar/domain/serie.py`: unidade e fator de capacidade.
3. `src/energia_solar/application/corte.py`.
4. `src/energia_solar/application/previsao.py`: variáveis e backtest.
5. `src/energia_solar/application/alerta.py`.
6. `tests/analise/test_previsao_e_alerta.py`: o teste de vazamento e o do corte.

## Conceitos

### Constrained-off

Quando o ONS manda a usina gerar menos do que poderia. Três razões na base:
**energética** (sobra energia no sistema), **confiabilidade** (segurança da
operação) e **elétrica** (linha ou equipamento externo indisponível). A
energia que deixou de ser gerada é a "geração não realizada", e o ONS apura
esse número.

### Geração verificada e geração de referência

A verificada é o que a usina mediu. A referência é a estimativa do ONS de
quanto ela geraria sem limitação. Sem corte, as duas ficam próximas. Com
corte, a verificada cai e a referência segue o sol.

### MW médio e MWh

Potência média numa meia hora, em MW. A energia dessa meia hora em MWh é a
potência vezes 0,5 hora.

### Fator de capacidade

Energia gerada dividida pela energia máxima possível da capacidade
disponível. Tira o tamanho do parque da conta, e por isso o modelo continua
valendo quando entram usinas novas.

### Persistência e skill

Persistência é prever que amanhã será igual a hoje. Em energia renovável, é
a referência mínima. Skill é `1 - RMSE do modelo / RMSE da persistência`:
positivo quer dizer que o modelo ajuda.

### Backtest com origem móvel

Simula o uso real: para cada mês, treina com tudo antes dele e prevê o mês.
Diferente de dividir a série aleatoriamente, que deixa o modelo ver o futuro.

### Vazamento em série temporal

Usar na variável um dado que não existiria na hora da previsão. Aqui o teste
troca tudo depois das 23h de D por 999 e confere que as variáveis de D+1 não
mudam.

## Perguntas de entrevista, com a resposta

**"Por que você não previu a geração medida?"**
Porque ela mistura o sol com a decisão da rede. Em 22 meses, 27% da energia
possível foi cortada. Um modelo treinado na verificada aprenderia a prever o
corte.

**"Seu modelo ganhou pouco da persistência. Ele serve?"**
Ganhou 5% em RMSE e empatou no MAE. Sem previsão meteorológica, a nuvem de
amanhã não está nos dados. Eu digo isso em vez de esconder, e o próximo passo
é a irradiância prevista como variável.

**"Como você validou?"**
Origem móvel mensal em 10 meses, só nas horas de sol, comparando com
persistência e média de 7 dias.

**"Como o alerta evita alarme falso em dia nublado?"**
Comparando a usina com as vizinhas, não com ela mesma. Nuvem regional derruba
todas juntas, e a participação de cada uma não muda.

**"E o corte da rede?"**
É o centro do projeto. Com a geração verificada saíram 2.214 alertas; com a
referência, 816. Dos alertas da verificada, 1.843 não aparecem pela
referência: é corte da rede que pareceria falha.

**"Como você garante que o dado que você baixou é o que você analisou?"**
Manifesto com SHA-256 e data de cada arquivo, download só do bucket oficial
por https e com limite de tamanho, e validação de colunas, tipos e repetição
antes de qualquer conta.

## Exercícios

1. Mude o limiar do alerta de 0,5 para 0,7 e veja quantos alertas novos
   aparecem.
2. Rode o backtest com 6 meses de teste e compare o skill.
3. Calcule a fração cortada por estado (`id_estado`) e veja onde o corte é
   maior.
