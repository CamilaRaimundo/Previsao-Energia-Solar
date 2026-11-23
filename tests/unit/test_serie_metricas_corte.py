"""Unidade de energia, série horária, métricas e corte, com conta à mão."""

from __future__ import annotations

import math

import pandas as pd
import pytest

from energia_solar.application.corte import por_hora, por_mes, por_razao
from energia_solar.domain.metricas import Erros, avaliar, skill
from energia_solar.domain.serie import energia_mwh, serie_horaria


def _linha(instante: str, geracao: float, referencia: float, perda: float = 0.0, razao=pd.NA):
    return {
        "id_subsistema": "NE",
        "id_estado": "BA",
        "nom_usina": "U",
        "id_ons": "U",
        "din_instante": pd.Timestamp(instante),
        "val_geracao": geracao,
        "val_disponibilidade": 100.0,
        "val_geracaoreferencia": referencia,
        "cod_razaorestricao": razao,
        "val_geracaonaorealizadaapurada": perda,
    }


class TestSerie:
    def test_mw_medio_de_meia_hora_vira_metade_em_mwh(self):
        assert energia_mwh(pd.Series([100.0])).iloc[0] == 50.0

    def test_duas_meias_horas_somam_a_hora(self):
        base = pd.DataFrame(
            [_linha("2026-01-01 10:00", 80, 100), _linha("2026-01-01 10:30", 60, 80)]
        )
        serie = serie_horaria(base)
        hora = serie.loc[pd.Timestamp("2026-01-01 10:00")]
        assert hora["referencia_mwh"] == 90.0
        assert hora["verificada_mwh"] == 70.0
        assert hora["disponibilidade_mw"] == 100.0
        assert hora["fator"] == pytest.approx(0.9)

    def test_hora_faltando_vira_buraco_e_nao_some(self):
        base = pd.DataFrame([_linha("2026-01-01 10:00", 1, 1), _linha("2026-01-01 13:00", 1, 1)])
        serie = serie_horaria(base)
        assert len(serie) == 4
        assert math.isnan(serie.loc[pd.Timestamp("2026-01-01 11:00"), "fator"])

    def test_sem_disponibilidade_o_fator_fica_indefinido(self):
        linha = _linha("2026-01-01 10:00", 0, 0) | {"val_disponibilidade": 0.0}
        assert math.isnan(serie_horaria(pd.DataFrame([linha]))["fator"].iloc[0])

    def test_base_vazia_e_recusada(self):
        with pytest.raises(ValueError):
            serie_horaria(pd.DataFrame(columns=list(_linha("2026-01-01", 0, 0))))


class TestMetricas:
    def test_valores_a_mao(self):
        e = avaliar([10.0, 20.0, 30.0], [12.0, 18.0, 33.0])
        assert e.mae == pytest.approx(7 / 3)
        assert e.rmse == pytest.approx(math.sqrt((4 + 4 + 9) / 3))
        assert e.nmae == pytest.approx((7 / 3) / 20)
        assert e.observacoes == 3

    def test_nulo_fica_de_fora(self):
        assert avaliar([1.0, float("nan")], [2.0, 5.0]).observacoes == 1

    def test_tamanhos_diferentes_e_tudo_nulo_sao_recusados(self):
        with pytest.raises(ValueError):
            avaliar([1.0], [1.0, 2.0])
        with pytest.raises(ValueError):
            avaliar([float("nan")], [1.0])

    def test_media_zero_deixa_o_nmae_indefinido(self):
        assert math.isnan(avaliar([0.0, 0.0], [1.0, 1.0]).nmae)

    def test_skill(self):
        modelo, referencia = Erros(1, 8.0, 0.1, 10), Erros(1, 10.0, 0.1, 10)
        assert skill(modelo, referencia) == pytest.approx(0.2)
        with pytest.raises(ValueError):
            skill(modelo, Erros(0, 0.0, 0.0, 10))


class TestCorte:
    @pytest.fixture
    def base(self):
        return pd.DataFrame(
            [
                _linha("2026-01-01 10:00", 40, 100, 60, "ENE"),
                _linha("2026-01-01 10:30", 100, 100),
                _linha("2026-02-01 11:00", 70, 100, 30, "REL"),
            ]
        ).astype({"cod_razaorestricao": "string"})

    def test_por_mes_a_mao(self, base):
        janeiro, fevereiro = por_mes(base)
        # Janeiro: referência (100 + 100)·0,5 = 100 MWh; perdidos 60·0,5 = 30 MWh.
        assert janeiro.referencia_gwh == pytest.approx(0.1)
        assert janeiro.nao_realizada_gwh == pytest.approx(0.03)
        assert janeiro.fracao_cortada == pytest.approx(0.3)
        assert fevereiro.fracao_cortada == pytest.approx(0.3)

    def test_por_razao_soma_um(self, base):
        razoes = por_razao(base)
        assert razoes == pytest.approx({"energética": 2 / 3, "elétrica": 1 / 3})

    def test_sem_corte_nao_tem_razao(self, base):
        assert por_razao(base.assign(val_geracaonaorealizadaapurada=0.0)) == {}

    def test_por_hora(self, base):
        horas = por_hora(base)
        assert horas[10] == pytest.approx(60 / 200)
        assert horas[11] == pytest.approx(0.3)
