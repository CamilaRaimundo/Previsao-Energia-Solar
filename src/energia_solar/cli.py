"""Linha de comando da Energia Solar.

python -m energia_solar baixar       baixa os meses do ONS e grava o manifesto com SHA-256
p7 analisar     corte, alertas e backtest; grava a série derivada e os resultados
p7 backtest     só o backtest, a partir da série derivada (não precisa de internet)
"""

from __future__ import annotations

from collections import Counter
from dataclasses import asdict
from pathlib import Path
from typing import Annotated, Any

import pandas as pd
import typer
from rich.console import Console
from rich.table import Table

from energia_solar.application.alerta import Motivo, alertas
from energia_solar.application.corte import por_hora, por_mes, por_razao
from energia_solar.application.previsao import Backtest, backtest
from energia_solar.domain.serie import serie_horaria
from energia_solar.infrastructure.ons import Mes, baixar, ler, meses_entre
from shared.execucao import atual, medir
from shared.registro import configurar
from shared.resultados import gravar_resultados

app = typer.Typer(
    help="Energia solar do Nordeste com dado aberto do ONS.",
    no_args_is_help=True,
    add_completion=False,
)
console = Console()

PASTA_BRUTA = Path("data/bruto")
SERIE_DERIVADA = Path("data/derivado/serie_horaria_ne.parquet")
INICIO, FIM = "2025-01", "2026-10"


def _mes(texto: str) -> Mes:
    ano, mes = texto.split("-")
    return Mes(int(ano), int(mes))


@app.callback()
def principal(verboso: Annotated[bool, typer.Option("--verboso", "-v")] = False) -> None:
    configurar("DEBUG" if verboso else "WARNING")


@app.command("baixar")
def baixar_comando(
    inicio: Annotated[str, typer.Option(help="AAAA-MM")] = INICIO,
    fim: Annotated[str, typer.Option(help="AAAA-MM")] = FIM,
    pasta: Annotated[Path, typer.Option()] = PASTA_BRUTA,
) -> None:
    """Baixa só o que falta; o manifesto registra hash e data de cada arquivo."""
    manifesto = baixar(meses_entre(_mes(inicio), _mes(fim)), pasta)
    console.print(f"manifesto: {manifesto}")


def _tabela_backtest(resultado: Backtest) -> None:
    tabela = Table(title="Backtest D+1, horas de sol, origem móvel mensal")
    for coluna in ("modelo", "MAE (MWh)", "RMSE (MWh)", "nMAE", "skill"):
        tabela.add_column(coluna)
    for nome, erro in resultado.total_mwh.items():
        tabela.add_row(
            nome,
            f"{erro.mae:,.0f}",
            f"{erro.rmse:,.0f}",
            f"{erro.nmae:.1%}",
            f"{resultado.skill[nome]:+.3f}",
        )
    console.print(tabela)


def _backtest_json(resultado: Backtest) -> dict[str, Any]:
    return {
        "total_mwh": {n: asdict(e) for n, e in resultado.total_mwh.items()},
        "skill_contra_persistencia": resultado.skill,
        "por_mes": [
            {"mes": d.mes, **{n: asdict(e) for n, e in d.erros_mwh.items()}}
            for d in resultado.dobras
        ],
    }


@app.command("backtest")
def backtest_comando(serie: Annotated[Path, typer.Option()] = SERIE_DERIVADA) -> None:
    """Backtest a partir da série derivada que fica no repositório."""
    _tabela_backtest(backtest(pd.read_parquet(serie)))


@app.command("analisar")
@medir("energia_solar", "analisar")
def analisar_comando(
    inicio: Annotated[str, typer.Option(help="AAAA-MM")] = INICIO,
    fim: Annotated[str, typer.Option(help="AAAA-MM")] = FIM,
    pasta: Annotated[Path, typer.Option()] = PASTA_BRUTA,
    serie_destino: Annotated[Path, typer.Option()] = SERIE_DERIVADA,
    resultados: Annotated[Path, typer.Option()] = Path("resultados/resultados.json"),
) -> None:
    """Lê os meses baixados, mede o corte, gera alertas e roda o backtest."""
    meses = meses_entre(_mes(inicio), _mes(fim))
    base = ler(pasta, meses)
    serie = serie_horaria(base)
    atual().contar("lidas", len(base))
    atual().contar("horas_na_serie", len(serie))
    serie_destino.parent.mkdir(parents=True, exist_ok=True)
    serie.to_parquet(serie_destino)

    cortes = por_mes(base)
    referencia_total = sum(c.referencia_gwh for c in cortes)
    perdida_total = sum(c.nao_realizada_gwh for c in cortes)
    tabela = Table(title="Corte de geração solar no Nordeste (ONS)")
    for coluna in ("mês", "referência (GWh)", "verificada (GWh)", "cortada"):
        tabela.add_column(coluna)
    for c in cortes:
        tabela.add_row(
            c.mes, f"{c.referencia_gwh:,.0f}", f"{c.verificada_gwh:,.0f}", f"{c.fracao_cortada:.1%}"
        )
    console.print(tabela)

    pela_referencia = alertas(base, "val_geracaoreferencia")
    pela_verificada = alertas(base, "val_geracao")
    motivos = Counter(a.motivo for a in pela_referencia)

    resultado = backtest(serie)
    _tabela_backtest(resultado)

    gravar_resultados(
        {
            "projeto": "Previsao-Energia-Solar",
            "dados": (
                "reais: ONS, Dados Abertos, Restrição de Operação por Constrained-off de "
                "Usinas Fotovoltaicas, licença CC BY"
            ),
            "periodo": {"inicio": inicio, "fim": fim},
            "usinas": int(base["id_ons"].nunique()),
            "linhas": len(base),
            "corte": {
                "referencia_gwh": referencia_total,
                "nao_realizada_gwh": perdida_total,
                "fracao_cortada": perdida_total / referencia_total if referencia_total else 0.0,
                "por_mes": [{**asdict(c), "fracao_cortada": c.fracao_cortada} for c in cortes],
                "por_razao": por_razao(base),
                "por_hora": por_hora(base),
            },
            "alertas": {
                "pela_referencia": len(pela_referencia),
                "pela_verificada": len(pela_verificada),
                "so_pela_verificada": len(
                    {(a.usina, a.dia) for a in pela_verificada}
                    - {(a.usina, a.dia) for a in pela_referencia}
                ),
                "usinas_com_alerta": len({a.usina for a in pela_referencia}),
                "por_motivo": {m.value: motivos.get(m, 0) for m in Motivo},
            },
            "backtest": _backtest_json(resultado),
        },
        resultados,
    )


@app.command("corte-spark")
@medir("energia_solar", "corte_spark")
def corte_spark_comando(
    inicio: Annotated[str, typer.Option(help="AAAA-MM")] = INICIO,
    fim: Annotated[str, typer.Option(help="AAAA-MM")] = FIM,
    pasta: Annotated[Path, typer.Option()] = PASTA_BRUTA,
) -> None:
    """O corte mensal calculado em Spark (precisa do grupo opcional 'spark' e de Java)."""
    from energia_solar.infrastructure import spark as sp

    arquivos = [pasta / m.arquivo for m in meses_entre(_mes(inicio), _mes(fim))]
    with sp.sessao() as sessao:
        cortes = sp.corte_por_mes(sp.ler(sessao, arquivos))
    atual().contar("meses", len(cortes))
    tabela = Table(title="Corte de geração solar no Nordeste, em Spark")
    for coluna in ("mês", "referência (GWh)", "cortada"):
        tabela.add_column(coluna)
    for c in cortes:
        tabela.add_row(c.mes, f"{c.referencia_gwh:,.0f}", f"{c.fracao_cortada:.1%}")
    console.print(tabela)
