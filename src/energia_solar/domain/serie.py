"""Da base por usina e meia hora para a série horária da região.

Unidade: o ONS publica MW médio de cada meia hora. Energia da meia hora em
MWh é o MW médio vezes 0,5. Somar o MW médio direto e chamar de MWh dobra a
energia sem dar erro nenhum.

Alvo da previsão: o **fator de capacidade de referência**, que é a geração de
referência dividida pela disponibilidade. Dois motivos:

* a geração verificada mistura clima com decisão da rede. Quando o ONS corta
  a usina, a verificada cai sem o sol ter mudado, e um modelo treinado nela
  aprende a prever o corte, não o recurso;
* o parque cresce todo mês. Em MWh, a série sobe por usina nova, e um modelo
  de árvore não extrapola nível que não viu no treino. O fator tira o
  tamanho do parque da conta.
"""

from __future__ import annotations

import pandas as pd

HORAS_POR_PATAMAR = 0.5


def energia_mwh(mw_medio: pd.Series) -> pd.Series:
    return mw_medio * HORAS_POR_PATAMAR


def serie_horaria(base: pd.DataFrame) -> pd.DataFrame:
    """Soma da região por hora: energias em MWh e disponibilidade em MW médio."""
    if base.empty:
        raise ValueError("base vazia")
    tabela = base.assign(
        hora=base["din_instante"].dt.floor("h"),
        referencia_mwh=energia_mwh(base["val_geracaoreferencia"]),
        verificada_mwh=energia_mwh(base["val_geracao"]),
        nao_realizada_mwh=energia_mwh(base["val_geracaonaorealizadaapurada"]),
        disponibilidade_mwh=energia_mwh(base["val_disponibilidade"]),
    )
    horaria = tabela.groupby("hora")[
        ["referencia_mwh", "verificada_mwh", "nao_realizada_mwh", "disponibilidade_mwh"]
    ].sum()
    # Disponibilidade somada em MWh numa hora é a potência média disponível.
    horaria = horaria.rename(columns={"disponibilidade_mwh": "disponibilidade_mw"})
    indice = pd.date_range(horaria.index.min(), horaria.index.max(), freq="h", name="hora")
    horaria = horaria.reindex(indice)
    horaria["fator"] = (horaria["referencia_mwh"] / horaria["disponibilidade_mw"]).where(
        horaria["disponibilidade_mw"] > 0
    )
    return horaria
