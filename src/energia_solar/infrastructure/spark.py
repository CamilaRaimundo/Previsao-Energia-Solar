"""O corte mensal de geração calculado em Spark.

A conta é a mesma do `application/corte.py` (pandas), escrita em PySpark,
para mostrar o que muda quando o dado não cabe numa máquina: leitura
distribuída dos Parquet mensais, transformação preguiçosa (nada roda até o
`collect`), agregação com shuffle por mês e o mesmo resultado que o pandas.

As regras de validação são as do leitor em pandas, e o teste compara os dois
resultados mês a mês:

* geração negativa vira zero (ruído do SCADA à noite);
* geração não realizada ausente vira zero;
* linha repetida por usina e instante é erro, nunca descartada em silêncio;
* só o subsistema Nordeste.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path

from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F

from energia_solar.application.corte import CorteDoMes
from energia_solar.domain.serie import HORAS_POR_PATAMAR
from energia_solar.infrastructure.ons import BaseInvalida

COLUNAS_NAO_NEGATIVAS = ("val_geracao", "val_disponibilidade", "val_geracaoreferencia")


@contextmanager
def sessao(nome: str = "energia-solar-corte", particoes: int = 8) -> Iterator[SparkSession]:
    """Sessão local com o mínimo de configuração explícita.

    `spark.sql.shuffle.partitions` cai de 200 (padrão de cluster) para 8: com um
    só computador, 200 partições pequenas gastam mais em agendar tarefa do que
    em calcular. A interface web fica desligada (nada exposto na rede).
    """
    spark = (
        SparkSession.builder.master("local[2]")
        .appName(nome)
        .config("spark.sql.shuffle.partitions", str(particoes))
        .config("spark.ui.enabled", "false")
        .config("spark.sql.session.timeZone", "UTC")
        .getOrCreate()
    )
    try:
        yield spark
    finally:
        spark.stop()


def ler(spark: SparkSession, arquivos: Sequence[Path], subsistema: str = "NE") -> DataFrame:
    if not arquivos:
        raise BaseInvalida("nenhum arquivo para ler")
    bruto = spark.read.parquet(*[str(a) for a in arquivos])
    tabela = bruto.select(
        "id_ons",
        "id_subsistema",
        F.col("din_instante").cast("timestamp").alias("din_instante"),
        *[F.greatest(F.col(c).cast("double"), F.lit(0.0)).alias(c) for c in COLUNAS_NAO_NEGATIVAS],
        F.coalesce(F.col("val_geracaonaorealizadaapurada").cast("double"), F.lit(0.0)).alias(
            "val_geracaonaorealizadaapurada"
        ),
    )
    repetidas = tabela.groupBy("id_ons", "din_instante").count().where(F.col("count") > 1).count()
    if repetidas:
        raise BaseInvalida(f"{repetidas} pares de usina e instante repetidos")
    return tabela.where(F.col("id_subsistema") == subsistema)


def corte_por_mes(tabela: DataFrame) -> list[CorteDoMes]:
    gwh = HORAS_POR_PATAMAR / 1000
    agregado = (
        tabela.groupBy(F.date_format("din_instante", "yyyy-MM").alias("mes"))
        .agg(
            (F.sum("val_geracaoreferencia") * gwh).alias("referencia"),
            (F.sum("val_geracao") * gwh).alias("verificada"),
            (F.sum("val_geracaonaorealizadaapurada") * gwh).alias("nao_realizada"),
        )
        .orderBy("mes")
    )
    return [
        CorteDoMes(
            str(linha["mes"]),
            float(linha["referencia"]),
            float(linha["verificada"]),
            float(linha["nao_realizada"]),
        )
        for linha in agregado.collect()
    ]
