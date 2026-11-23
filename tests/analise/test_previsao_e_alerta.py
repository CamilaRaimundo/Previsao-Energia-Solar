"""Previsão sem vazamento, backtest honesto e alerta que separa falha de corte."""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest
from typer.testing import CliRunner

from energia_solar.application.alerta import Motivo, alertas
from energia_solar.application.previsao import backtest, variaveis
from energia_solar.cli import app
from energia_solar.domain.serie import serie_horaria
from energia_solar.infrastructure.ons import Mes


@pytest.fixture(scope="module")
def serie_longa(fabrica):
    return serie_horaria(fabrica(dias=400, usinas=("U1", "U2")))


class TestVariaveis:
    def test_dia_seguinte_nao_enxerga_depois_da_previsao(self, serie_longa):
        fator = serie_longa["fator"]
        emissao = pd.Timestamp("2025-06-10 23:00")
        alterado = fator.copy()
        alterado[alterado.index > emissao] = 999.0
        dia_seguinte = slice("2025-06-11 00:00", "2025-06-11 23:00")
        pd.testing.assert_frame_equal(
            variaveis(fator).loc[dia_seguinte], variaveis(alterado).loc[dia_seguinte]
        )

    def test_defasagem_e_a_mesma_hora_de_ontem(self, serie_longa):
        tabela = variaveis(serie_longa["fator"])
        hora = pd.Timestamp("2025-03-05 12:00")
        assert (
            tabela.loc[hora, "defasagem_24h"]
            == serie_longa.loc[hora - pd.Timedelta(days=1), "fator"]
        )

    def test_indice_sem_data_e_recusado(self):
        with pytest.raises(TypeError):
            variaveis(pd.Series([1.0, 2.0]))


class TestBacktest:
    @pytest.fixture(scope="class")
    def resultado(self, serie_longa):
        return backtest(serie_longa, meses_de_teste=4)

    def test_treino_sempre_antes_do_mes_testado(self, resultado):
        for dobra in resultado.dobras:
            assert dobra.fim_do_treino < pd.Period(dobra.mes).start_time

    def test_persistencia_tem_skill_zero_por_definicao(self, resultado):
        assert resultado.skill["persistencia"] == 0.0

    def test_modelo_nao_perde_da_persistencia_e_ganha_da_media(self, resultado):
        # Sem previsão do tempo, repetir ontem é difícil de bater: o dia de
        # amanhã depende da nuvem de amanhã. O que se exige do modelo é não
        # ficar pior que a persistência e ganhar da média de 7 dias, que
        # atrasa a resposta a uma mudança de tempo.
        assert resultado.skill["lightgbm"] > -0.02
        assert resultado.skill["lightgbm"] > resultado.skill["media_7d"]

    def test_serie_curta_e_recusada(self, serie_longa):
        with pytest.raises(ValueError):
            backtest(serie_longa.loc[:"2025-03-31"], meses_de_teste=10)
        with pytest.raises(ValueError):
            backtest(serie_longa, meses_de_teste=0)


class TestAlerta:
    def test_usina_saudavel_nao_alerta(self, base):
        assert alertas(base) == []

    def test_queda_da_usina_e_pega_nos_dias_certos(self, base):
        dias = pd.to_datetime(["2025-02-10", "2025-02-11"])
        caiu = (base["id_ons"] == "U2") & base["din_instante"].dt.normalize().isin(dias)
        base.loc[caiu, ["val_geracao", "val_geracaoreferencia"]] *= 0.1
        encontrados = alertas(base)
        assert [(a.usina, a.dia) for a in encontrados] == [("U2", d) for d in dias]
        assert all(a.motivo is Motivo.sem_explicacao for a in encontrados)

    def test_dia_nublado_na_regiao_inteira_nao_alerta(self, base):
        nublado = base["din_instante"].dt.normalize() == pd.Timestamp("2025-02-10")
        base.loc[nublado, ["val_geracao", "val_geracaoreferencia"]] *= 0.2
        assert alertas(base) == []

    def test_corte_da_rede_so_alerta_quem_olha_a_verificada(self, base):
        cortado = (base["id_ons"] == "U3") & (
            base["din_instante"].dt.normalize() == pd.Timestamp("2025-02-10")
        )
        base.loc[cortado, "val_geracao"] *= 0.1
        assert alertas(base, "val_geracaoreferencia") == []
        assert [a.usina for a in alertas(base, "val_geracao")] == ["U3"]

    def test_indisponibilidade_declarada_e_separada(self, base):
        parado = (base["id_ons"] == "U1") & (
            base["din_instante"].dt.normalize() == pd.Timestamp("2025-02-10")
        )
        base.loc[parado, ["val_geracao", "val_geracaoreferencia", "val_disponibilidade"]] *= 0.1
        (encontrado,) = alertas(base)
        assert encontrado.motivo is Motivo.indisponibilidade_declarada

    def test_serie_desconhecida_e_recusada(self, base):
        with pytest.raises(ValueError):
            alertas(base, "val_disponibilidade")


def test_linha_de_comando_de_ponta_a_ponta(tmp_path, fabrica, monkeypatch):
    bruta = tmp_path / "bruto"
    bruta.mkdir()
    base = fabrica(dias=365, usinas=("U1", "U2", "U3"))
    for periodo, parte in base.groupby(base["din_instante"].dt.to_period("M")):
        parte.to_parquet(bruta / Mes(periodo.year, periodo.month).arquivo)
    serie = tmp_path / "serie.parquet"
    destino = tmp_path / "resultados.json"
    runner = CliRunner()
    saida = runner.invoke(
        app,
        [
            "analisar",
            "--inicio", "2025-01",
            "--fim", "2025-12",
            "--pasta", str(bruta),
            "--serie-destino", str(serie),
            "--resultados", str(destino),
        ],
    )  # fmt: skip
    assert saida.exit_code == 0, saida.output
    dados = json.loads(destino.read_text(encoding="utf-8"))
    assert dados["usinas"] == 3
    assert dados["alertas"]["pela_referencia"] == 0
    assert dados["alertas"]["so_pela_verificada"] == 0
    assert dados["corte"]["fracao_cortada"] == 0.0
    assert set(dados["backtest"]["skill_contra_persistencia"]) == {
        "persistencia",
        "media_7d",
        "lightgbm",
    }
    assert np.isfinite(dados["backtest"]["total_mwh"]["lightgbm"]["rmse"])
    assert runner.invoke(app, ["backtest", "--serie", str(serie)]).exit_code == 0
