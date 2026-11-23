"""Quanto da energia solar possível a rede deixou de usar (constrained-off).

O ONS limita a geração quando a rede não comporta (razão elétrica, REL), por
confiabilidade (CNF) ou porque sobra energia no sistema (razão energética,
ENE). A diferença entre a referência e a verificada nesses períodos é a
geração não realizada, que o próprio ONS apura.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from energia_solar.domain.serie import energia_mwh

RAZOES = {
    "ENE": "energética",
    "CNF": "confiabilidade",
    "REL": "elétrica",
    "PAR": "parecer de acesso",
}


@dataclass(frozen=True)
class CorteDoMes:
    mes: str
    referencia_gwh: float
    verificada_gwh: float
    nao_realizada_gwh: float

    @property
    def fracao_cortada(self) -> float:
        return self.nao_realizada_gwh / self.referencia_gwh if self.referencia_gwh else 0.0


def por_mes(base: pd.DataFrame) -> list[CorteDoMes]:
    tabela = base.assign(
        mes=base["din_instante"].dt.to_period("M").astype(str),
        referencia=energia_mwh(base["val_geracaoreferencia"]) / 1000,
        verificada=energia_mwh(base["val_geracao"]) / 1000,
        nao_realizada=energia_mwh(base["val_geracaonaorealizadaapurada"]) / 1000,
    )
    soma = tabela.groupby("mes")[["referencia", "verificada", "nao_realizada"]].sum()
    return [
        CorteDoMes(
            str(mes), float(linha.referencia), float(linha.verificada), float(linha.nao_realizada)
        )
        for mes, linha in soma.iterrows()
    ]


def por_razao(base: pd.DataFrame) -> dict[str, float]:
    """Fração da geração não realizada por razão do corte."""
    perdida = energia_mwh(base["val_geracaonaorealizadaapurada"])
    total = float(perdida.sum())
    if total == 0:
        return {}
    razao = base["cod_razaorestricao"].astype("string").fillna("sem razão")
    soma = perdida.groupby(razao).sum() / total
    return {
        RAZOES.get(str(k), str(k)): float(v)
        for k, v in soma.sort_values(ascending=False).items()
        if v > 0
    }


def por_hora(base: pd.DataFrame) -> dict[int, float]:
    """Fração da referência cortada em cada hora do dia."""
    hora = base["din_instante"].dt.hour
    referencia = base["val_geracaoreferencia"].groupby(hora).sum()
    perdida = base["val_geracaonaorealizadaapurada"].groupby(hora).sum()
    fracao = (perdida / referencia).where(referencia > 0, 0.0)
    return {int(h): float(v) for h, v in zip(fracao.index, fracao.to_numpy(), strict=True)}
