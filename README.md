# Previsão de Energia Solar no Nordeste

[![CI](https://github.com/CamilaRaimundo/Previsao-Energia-Solar/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/CamilaRaimundo/Previsao-Energia-Solar/actions/workflows/ci.yml)

Parte do [Portfólio de Ciência de Dados](https://github.com/CamilaRaimundo/Portfolio-Ciencia-de-Dados) de Camila Pereira Raimundo. Site do projeto: [previsao-energia-solar.vercel.app](https://previsao-energia-solar.vercel.app).

Projeto com **dado real e público do ONS**, cobrindo as 59 usinas e conjuntos
fotovoltaicos centralizados do Nordeste, de janeiro de 2025 a outubro de
2026. Três perguntas:

1. Quanto da energia solar possível a rede deixou de usar?
2. Dá para prever o recurso do dia seguinte melhor que "igual a hoje"?
3. Quais usinas geraram abaixo das vizinhas sem que o corte explique?

> **Dados reais.** Fonte: ONS, Dados Abertos, *Dados de Restrição de
> Operação por Constrained-off de Usinas Fotovoltaicas*
> (`restricao_coff_fotovoltaica`), licença Creative Commons Atribuição.
> Acesso em 23/11/2026. O ONS avisa que a base passa por consistência e pode
> ser republicada; o `data/bruto/manifesto.json` guarda o SHA-256 de cada
> arquivo baixado. A série horária derivada (`data/derivado/`) fica no
> repositório para o backtest rodar sem internet.

![O pior mês foi 2025-08, com 39,0% cortado.](docs/resultado.png)

## Por que este projeto existe

Retoma o tema da minha iniciação científica: previsão de geração solar. As
vagas de cientista de dados pedem séries temporais com validação honesta, e o
setor elétrico é um dos que mais contratam. O projeto mostra o que um
notebook comum esconde: **a geração medida não é o recurso solar**. Quando a
rede corta a usina, a geração cai sem o sol mudar. Separar as duas coisas
muda a previsão e muda o alerta.

## O que está medido

1.547.520 linhas de meia hora. Os números saem de
`resultados/resultados.json`.

### 1. O corte de geração

| Indicador | Valor |
| --- | ---: |
| Energia possível (geração de referência) | 43.667 GWh |
| Energia não realizada por corte | 11.793 GWh |
| **Fração cortada** | **27,0%** |
| Mês com mais corte | ago/2025, 39,0% |
| Mês com menos corte | fev/2026, 9,9% |

| Razão do corte (definição do ONS) | Parte da energia cortada |
| --- | ---: |
| Energética (sobra energia no sistema) | 72,9% |
| Confiabilidade | 17,4% |
| Elétrica (indisponibilidade externa) | 9,7% |

O corte se concentra das 9h às 11h, quando mais de 35% da energia possível
não é aproveitada. É a hora em que o sol está alto e a carga do sistema
ainda não subiu.

### 2. Previsão do dia seguinte

Backtest com origem móvel: para cada mês de jan/2026 a out/2026, o modelo
treina com tudo que veio antes e prevê as 24 horas de cada dia daquele mês.
Erro medido nas 4.906 horas de sol.

| Modelo | MAE (MWh) | RMSE (MWh) | nMAE | Skill sobre a persistência |
| --- | ---: | ---: | ---: | ---: |
| Persistência (igual a ontem) | 433 | 680 | 9,4% | 0 |
| Média de 7 dias | 445 | 675 | 9,7% | +0,7% |
| LightGBM | 435 | 646 | 9,5% | **+5,1%** |

Leitura honesta: o LightGBM reduz o erro grande (RMSE 5% menor) e empata no
erro médio. Sem previsão do tempo como entrada, a nuvem de amanhã é
imprevisível, e repetir ontem já é uma referência forte. O próximo ganho real
viria de previsão meteorológica numérica (irradiância prevista), não de outro
algoritmo.

### 3. Alerta de falha

Cada usina é comparada com as vizinhas: a participação dela na energia da
região não deve cair à metade da sua mediana dos 14 dias anteriores.

| Série usada no alerta | Alertas (usina × dia) |
| --- | ---: |
| Geração verificada | 2.214 |
| **Geração de referência** | **816** |

**1.843 alertas só aparecem pela verificada**: a queda daquele dia veio do
corte que a rede mandou fazer, não da usina. Com a referência, o corte sai da conta, e o que sobra é
falha, manutenção ou problema de medição. Dos 816:

- 79 coincidem com queda da disponibilidade declarada pela usina;
- 737 aparecem sem indisponibilidade declarada, que é o caso que pede
  investigação.

52 das 59 usinas tiveram pelo menos um alerta no período. O projeto não
publica nome de usina: alerta estatístico não é prova de falha.

## Cinco decisões do projeto

**1. Prever o recurso, não a geração medida.** O alvo é a geração de
referência, que o ONS calcula como "o que a usina geraria sem limitação". A
verificada mistura sol com decisão de despacho.

**2. Fator de capacidade em vez de MWh.** O parque cresceu de 1.460 para
2.797 GWh possíveis por mês no período. Em MWh, um modelo de árvore não
extrapola um nível que não viu no treino. O alvo é a referência dividida pela
disponibilidade, e o MWh volta multiplicando pela disponibilidade de ontem.

**3. Tudo defasado 24 horas.** A previsão sai às 23h de D. Um teste troca
todos os valores depois desse instante e confere que nenhuma variável de D+1
muda.

**4. Avaliar só com sol.** De noite todo modelo acerta o zero, e contar a
noite faria qualquer modelo parecer bom.

**5. Unidade.** O ONS publica MW médio por meia hora. Energia em MWh é MW
médio vezes 0,5. Somar direto dobra a energia sem dar erro.

## Como funciona

```mermaid
flowchart LR
    O[(ONS<br/>Parquet mensal)] -->|https, lista fechada,<br/>limite e SHA-256| B[data/bruto<br/>manifesto]
    B --> V[validação<br/>colunas, tipos,<br/>repetição]
    V --> C[corte<br/>por mês, razão e hora]
    V --> A[alerta<br/>participação contra vizinhas]
    V --> S[série horária<br/>fator de capacidade]
    S --> P[backtest D+1<br/>persistência, média, LightGBM]
    C & A & P --> R[resultados.json]
```

## A mesma conta em Spark

O corte mensal também é calculado em **PySpark** (`infrastructure/spark.py`):
leitura dos Parquet mensais, as mesmas regras de validação do leitor em pandas
(negativo vira zero, linha repetida é erro, só o Nordeste) e agregação por mês.
O teste compara os dois resultados no dado real: batem até a nona casa decimal,
e a diferença que sobra é a ordem da soma em ponto flutuante.

Duas escolhas de configuração que mostram o porquê de cada parâmetro:
`spark.sql.shuffle.partitions` cai de 200 (pensado para cluster) para 8, porque
num computador só 200 partições pequenas gastam mais em agendar tarefa do que
em calcular; e a interface web do Spark fica desligada, para nada ficar exposto
na rede.

```bash
uv run python -m energia_solar corte-spark      # precisa de Java 17 ou 21
```

## Como rodar

```bash
uv sync --all-groups

uv run python -m energia_solar baixar      # cerca de 30 MB, só o que falta
uv run python -m energia_solar analisar    # corte, alertas, backtest e resultados
uv run python -m energia_solar backtest    # só o backtest, sem internet
```

## Como testar

```bash
uv run pytest -m "not live"   # 49 testes; 1 pula sem o dado bruto do ONS baixado
uv run pytest -m live         # 1 teste contra o ONS real
```

| Grupo | O que prova |
| --- | --- |
| Download | só o bucket oficial por https; arquivo grande demais para no meio e não deixa resto; manifesto evita baixar de novo e detecta arquivo alterado |
| Validação | coluna ausente e linha repetida recusadas; ruído negativo vira zero |
| Conta à mão | meia hora em MWh, soma da hora, métricas, skill, corte por mês, razão e hora |
| Previsão | nenhuma variável enxerga depois da emissão; treino sempre antes do mês testado; o modelo não perde da persistência |
| Alerta | queda pega nos dias certos; dia nublado na região não alerta; corte da rede só alerta quem usa a verificada; indisponibilidade declarada separada |

## Limites

- Sem previsão meteorológica, o ganho sobre a persistência é pequeno. É o
  principal limite, e está medido.
- A geração de referência é uma estimativa do ONS (procedimento RO-AO.BR.13),
  não uma medida direta do sol.
- O alerta usa o dia inteiro. Uma falha de duas horas numa usina grande pode
  não derrubar a participação diária à metade.
- O período tem 22 meses, então o modelo viu cada estação do ano uma ou duas
  vezes.

## Autora

Camila Pereira Raimundo. [LinkedIn](https://www.linkedin.com/in/camila-pereira-raimundo)
