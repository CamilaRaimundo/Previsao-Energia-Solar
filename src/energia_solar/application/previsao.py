"""Previsão do dia seguinte (D+1) e backtest com origem móvel.

A previsão sai no fim do dia D para as 24 horas de D+1. Tudo que entra nela
precisa existir às 23h de D. Por isso toda variável é defasada em pelo menos
24 horas: a hora 23 de D+1 enxerga a hora 23 de D, e nada depois. Um teste
altera os valores depois do instante da previsão e confere que as variáveis
de D+1 não mudam.

Três candidatos:

1. **Persistência**: amanhã igual a hoje, na mesma hora. É a referência que
   qualquer previsão de energia precisa bater.
2. **Média de 7 dias** na mesma hora.
3. **LightGBM** com defasagens, média, máximo de 14 dias (aproxima o céu
   limpo) e calendário.

Sem previsão do tempo como entrada, nuvem de amanhã é imprevisível. O
projeto diz isso em vez de esconder: o ganho possível sobre a persistência
é limitado, e o README mostra quanto foi.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import lightgbm as lgb
import numpy as np
import pandas as pd

from energia_solar.domain.metricas import Erros, avaliar, skill

SEMENTE = 20261016
VARIAVEIS: tuple[str, ...] = (
    "defasagem_24h",
    "defasagem_48h",
    "media_7d",
    "maximo_14d",
    "hora",
    "dia_do_ano_seno",
    "dia_do_ano_cosseno",
)
DIAS_DE_AQUECIMENTO = 15


def variaveis(fator: pd.Series) -> pd.DataFrame:
    """Variáveis de cada hora, usando só o que existia 24 horas antes dela."""
    if not isinstance(fator.index, pd.DatetimeIndex):
        raise TypeError("a série precisa de índice de data e hora")
    serie = fator.astype(float)
    indice = pd.DatetimeIndex(serie.index)
    mesma_hora = serie.groupby(indice.hour)
    defasada = mesma_hora.shift(1)
    dia = indice.dayofyear.to_numpy()
    return pd.DataFrame(
        {
            "defasagem_24h": defasada,
            "defasagem_48h": mesma_hora.shift(2),
            "media_7d": defasada.groupby(indice.hour).transform(
                lambda s: s.rolling(7, min_periods=5).mean()
            ),
            "maximo_14d": defasada.groupby(indice.hour).transform(
                lambda s: s.rolling(14, min_periods=10).max()
            ),
            "hora": indice.hour,
            "dia_do_ano_seno": np.sin(2 * np.pi * dia / 365.25),
            "dia_do_ano_cosseno": np.cos(2 * np.pi * dia / 365.25),
        },
        index=serie.index,
    )


Previsor = Callable[[pd.DataFrame, pd.Series, pd.DataFrame], np.ndarray]


def persistencia(_treino: pd.DataFrame, _alvo: pd.Series, teste: pd.DataFrame) -> np.ndarray:
    return teste["defasagem_24h"].to_numpy()


def media_7d(_treino: pd.DataFrame, _alvo: pd.Series, teste: pd.DataFrame) -> np.ndarray:
    return teste["media_7d"].to_numpy()


def gradiente(treino: pd.DataFrame, alvo: pd.Series, teste: pd.DataFrame) -> np.ndarray:
    modelo = lgb.LGBMRegressor(
        n_estimators=400,
        learning_rate=0.03,
        num_leaves=31,
        min_child_samples=40,
        subsample=0.8,
        subsample_freq=1,
        colsample_bytree=0.9,
        objective="l1",
        random_state=SEMENTE,
        deterministic=True,
        force_row_wise=True,
        verbose=-1,
    )
    modelo.fit(treino[list(VARIAVEIS)], alvo)
    previsto = np.asarray(modelo.predict(teste[list(VARIAVEIS)]), dtype=float)
    return np.asarray(np.clip(previsto, 0.0, None), dtype=float)


CANDIDATOS: dict[str, Previsor] = {
    "persistencia": persistencia,
    "media_7d": media_7d,
    "lightgbm": gradiente,
}


@dataclass(frozen=True)
class Dobra:
    mes: str
    fim_do_treino: pd.Timestamp
    erros_mwh: dict[str, Erros]


@dataclass(frozen=True)
class Backtest:
    dobras: list[Dobra]
    total_mwh: dict[str, Erros]
    skill: dict[str, float]


def backtest(serie: pd.DataFrame, meses_de_teste: int = 10) -> Backtest:
    """Origem móvel mensal: para cada mês, treina com tudo antes dele.

    O erro é medido em MWh (fator previsto vezes a disponibilidade da mesma
    hora do dia anterior, que é o que se conhece no momento da previsão) e
    só nas horas de sol, onde o máximo de 14 dias é positivo. Contar a noite,
    em que todo modelo acerta o zero, faria qualquer modelo parecer bom.
    """
    if meses_de_teste < 1:
        raise ValueError("pelo menos um mês de teste")
    tabela = variaveis(serie["fator"]).assign(
        alvo=serie["fator"],
        observado_mwh=serie["referencia_mwh"],
        disponibilidade_ontem=serie["disponibilidade_mw"]
        .groupby(pd.DatetimeIndex(serie.index).hour)
        .shift(1),
    )
    inicio_valido = tabela.index.min() + pd.Timedelta(days=DIAS_DE_AQUECIMENTO)
    tabela = tabela[tabela.index >= inicio_valido]
    tabela = tabela[tabela["maximo_14d"] > 0].dropna()
    meses = tabela.index.to_period("M").unique().sort_values()
    if len(meses) <= meses_de_teste:
        raise ValueError("série curta demais para o número de meses de teste")

    dobras: list[Dobra] = []
    previsto_total: dict[str, list[np.ndarray]] = {n: [] for n in CANDIDATOS}
    observado_total: list[np.ndarray] = []
    for periodo in meses[-meses_de_teste:]:
        no_mes = tabela.index.to_period("M") == periodo
        treino, teste = tabela[tabela.index < teste_inicio(periodo)], tabela[no_mes]
        observado = teste["observado_mwh"].to_numpy()
        erros: dict[str, Erros] = {}
        for nome, previsor in CANDIDATOS.items():
            fator = previsor(treino, treino["alvo"], teste)
            mwh = fator * teste["disponibilidade_ontem"].to_numpy()
            erros[nome] = avaliar(observado, mwh)
            previsto_total[nome].append(mwh)
        observado_total.append(observado)
        dobras.append(Dobra(str(periodo), treino.index.max(), erros))

    tudo = np.concatenate(observado_total)
    total = {n: avaliar(tudo, np.concatenate(p)) for n, p in previsto_total.items()}
    return Backtest(
        dobras=dobras,
        total_mwh=total,
        skill={n: skill(e, total["persistencia"]) for n, e in total.items()},
    )


def teste_inicio(periodo: pd.Period) -> pd.Timestamp:
    return periodo.start_time
