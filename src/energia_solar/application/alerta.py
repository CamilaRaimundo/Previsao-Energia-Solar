"""Alerta de usina que gera abaixo do esperado.

Comparar a usina com ela mesma ontem não serve: dia nublado derruba todas, e
o alerta dispararia na região inteira. Aqui a comparação é com as vizinhas.
Para cada usina e dia:

    participação = energia da usina / energia da região

A participação de uma usina saudável muda pouco de um dia para o outro, com
sol ou com nuvem. O alerta dispara quando ela cai abaixo de metade da sua
mediana dos 14 dias anteriores.

A escolha da série é o ponto do projeto. Com a **geração verificada**, o
corte da rede (que o ONS manda a usina fazer) aparece como queda e vira
alarme falso. Com a **geração de referência**, o corte some, e o que sobra é
o que a usina não conseguiria gerar nem sem restrição: falha, manutenção ou
medição. A disponibilidade declarada separa os dois últimos casos.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

import pandas as pd

from energia_solar.domain.serie import energia_mwh

JANELA_DIAS = 14
MINIMO_DE_DIAS = 7
LIMIAR = 0.5
ENERGIA_MINIMA_DA_REGIAO_MWH = 1.0


class Motivo(StrEnum):
    indisponibilidade_declarada = "indisponibilidade declarada"
    sem_explicacao = "queda sem indisponibilidade declarada"


@dataclass(frozen=True)
class Alerta:
    usina: str
    dia: pd.Timestamp
    participacao: float
    esperado: float
    motivo: Motivo


def _diario(base: pd.DataFrame, coluna: str) -> pd.DataFrame:
    tabela = base.assign(
        dia=base["din_instante"].dt.normalize(),
        energia=energia_mwh(base[coluna]),
    )
    return tabela.pivot_table(
        index="dia", columns="id_ons", values="energia", aggfunc="sum", fill_value=0.0
    )


def alertas(base: pd.DataFrame, coluna: str = "val_geracaoreferencia") -> list[Alerta]:
    """Alertas por usina e dia, usando a série escolhida."""
    if coluna not in ("val_geracaoreferencia", "val_geracao"):
        raise ValueError("a série precisa ser a referência ou a verificada")
    energia = _diario(base, coluna)
    regiao = energia.sum(axis=1)
    participacao = energia.div(regiao.where(regiao >= ENERGIA_MINIMA_DA_REGIAO_MWH), axis=0)
    esperado = participacao.shift(1).rolling(JANELA_DIAS, min_periods=MINIMO_DE_DIAS).median()
    queda = (participacao < LIMIAR * esperado) & (esperado > 0)

    disponibilidade = _diario(base, "val_disponibilidade")
    disp_esperada = (
        disponibilidade.shift(1).rolling(JANELA_DIAS, min_periods=MINIMO_DE_DIAS).median()
    )
    disp_caiu = disponibilidade < LIMIAR * disp_esperada

    # Formato longo, uma linha por usina e dia. A primeira versão usava
    # `queda[queda].stack()`, e no pandas 2 o `stack` não descarta mais os
    # nulos: todo par usina e dia virava alerta.
    longo = _longo(queda, "queda").assign(
        participacao=_longo(participacao, "v")["v"],
        esperado=_longo(esperado, "v")["v"],
        disp_caiu=_longo(disp_caiu.reindex_like(queda).fillna(False), "v")["v"],
    )
    marcados = longo[longo["queda"].astype(bool)].sort_values(["dia", "usina"])
    return [
        Alerta(
            usina=str(linha["usina"]),
            dia=pd.Timestamp(linha["dia"]),
            participacao=float(linha["participacao"]),
            esperado=float(linha["esperado"]),
            motivo=Motivo.indisponibilidade_declarada
            if bool(linha["disp_caiu"])
            else Motivo.sem_explicacao,
        )
        for linha in marcados.to_dict("records")
    ]


def _longo(largo: pd.DataFrame, nome: str) -> pd.DataFrame:
    tabela = largo.rename_axis(index="dia", columns="usina").reset_index()
    return tabela.melt(id_vars="dia", var_name="usina", value_name=nome)
