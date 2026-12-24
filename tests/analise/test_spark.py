"""O corte mensal em Spark contra o pandas, nas regras e no dado real."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

pyspark = pytest.importorskip("pyspark", reason="grupo opcional 'spark' não instalado")

from energia_solar.application.corte import por_mes  # noqa: E402
from energia_solar.infrastructure import spark as sp  # noqa: E402
from energia_solar.infrastructure.ons import BaseInvalida, Mes, ler  # noqa: E402

pytestmark = pytest.mark.slow
PASTA_BRUTA = Path(__file__).resolve().parents[2] / "data" / "bruto"


@pytest.fixture(scope="module")
def spark():
    with sp.sessao("energia-solar-teste", particoes=2) as sessao:
        yield sessao


def _linha(
    usina: str, instante: str, geracao: float, subsistema: str = "NE", perdida: float | None = 1.0
):
    return {
        "id_ons": usina,
        "id_subsistema": subsistema,
        "din_instante": pd.Timestamp(instante),
        "val_geracao": geracao,
        "val_disponibilidade": 10.0,
        "val_geracaoreferencia": 10.0,
        "val_geracaonaorealizadaapurada": perdida,
    }


def _gravar(tmp_path: Path, linhas: list[dict[str, object]]) -> Path:
    caminho = tmp_path / "amostra.parquet"
    pd.DataFrame(linhas).to_parquet(caminho)
    return caminho


def test_negativo_vira_zero_ausente_vira_zero_e_so_nordeste(spark, tmp_path):
    arquivo = _gravar(
        tmp_path,
        [
            _linha("U1", "2026-01-01 10:00", -5.0),
            _linha("U1", "2026-01-01 10:30", 8.0, perdida=None),
            _linha("U2", "2026-01-01 10:00", 100.0, subsistema="SE"),
        ],
    )
    [janeiro] = sp.corte_por_mes(sp.ler(spark, [arquivo]))
    assert janeiro.mes == "2026-01"
    assert janeiro.verificada_gwh == pytest.approx((0.0 + 8.0) * 0.5 / 1000)
    assert janeiro.nao_realizada_gwh == pytest.approx(1.0 * 0.5 / 1000)


def test_linha_repetida_e_erro(spark, tmp_path):
    arquivo = _gravar(
        tmp_path, [_linha("U1", "2026-01-01 10:00", 1.0), _linha("U1", "2026-01-01 10:00", 2.0)]
    )
    with pytest.raises(BaseInvalida, match="repetidos"):
        sp.ler(spark, [arquivo])


def test_sem_arquivo_e_erro(spark):
    with pytest.raises(BaseInvalida):
        sp.ler(spark, [])


@pytest.mark.skipif(not PASTA_BRUTA.exists(), reason="dado bruto do ONS não baixado")
def test_spark_e_pandas_dao_o_mesmo_corte_no_dado_real(spark):
    arquivos = sorted(PASTA_BRUTA.glob("*.parquet"))[:3]
    meses = [Mes(int(a.stem.split("_")[-2]), int(a.stem.split("_")[-1])) for a in arquivos]
    pelo_spark = sp.corte_por_mes(sp.ler(spark, arquivos))
    pelo_pandas = por_mes(ler(PASTA_BRUTA, meses))
    assert [c.mes for c in pelo_spark] == [c.mes for c in pelo_pandas]
    for a, b in zip(pelo_spark, pelo_pandas, strict=True):
        assert a.referencia_gwh == pytest.approx(b.referencia_gwh, rel=1e-9)
        assert a.nao_realizada_gwh == pytest.approx(b.nao_realizada_gwh, rel=1e-9)
