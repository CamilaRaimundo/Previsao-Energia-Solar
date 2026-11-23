"""Download e leitura: origem fechada, limite, manifesto e validação."""

from __future__ import annotations

import json

import httpx
import numpy as np
import pandas as pd
import pytest

from energia_solar.infrastructure import ons
from energia_solar.infrastructure.ons import (
    ArquivoGrandeDemais,
    BaseInvalida,
    Mes,
    OrigemNaoPermitida,
    baixar,
    conferir_origem,
    ler,
    meses_entre,
    validar,
)


class TestMes:
    def test_nome_e_url_do_arquivo(self):
        mes = Mes(2026, 3)
        assert mes.arquivo == "RESTRICAO_COFF_FOTOVOLTAICA_2026_03.parquet"
        assert mes.url.startswith("https://ons-aws-prod-opendata.s3.amazonaws.com/")

    @pytest.mark.parametrize(("ano", "mes"), [(2026, 0), (2026, 13), (1999, 1)])
    def test_mes_invalido_e_recusado(self, ano, mes):
        with pytest.raises(ValueError):
            Mes(ano, mes)

    def test_intervalo_atravessa_o_ano(self):
        meses = meses_entre(Mes(2025, 11), Mes(2026, 2))
        assert [(m.ano, m.mes) for m in meses] == [(2025, 11), (2025, 12), (2026, 1), (2026, 2)]

    def test_intervalo_invertido_e_recusado(self):
        with pytest.raises(ValueError):
            meses_entre(Mes(2026, 2), Mes(2025, 11))


class TestOrigem:
    @pytest.mark.parametrize(
        "url",
        [
            "http://ons-aws-prod-opendata.s3.amazonaws.com/x.parquet",
            "https://exemplo.com/x.parquet",
            "https://ons-aws-prod-opendata.s3.amazonaws.com.exemplo.com/x.parquet",
        ],
    )
    def test_fora_do_bucket_oficial_e_recusado(self, url):
        with pytest.raises(OrigemNaoPermitida):
            conferir_origem(url)


def _cliente(conteudo: bytes, chamadas: list[str]) -> httpx.Client:
    def responder(pedido: httpx.Request) -> httpx.Response:
        chamadas.append(str(pedido.url))
        return httpx.Response(200, content=conteudo)

    return httpx.Client(transport=httpx.MockTransport(responder))


class TestDownload:
    def test_baixa_grava_manifesto_e_nao_baixa_de_novo(self, tmp_path):
        chamadas: list[str] = []
        with _cliente(b"conteudo-de-teste", chamadas) as cliente:
            caminho = baixar([Mes(2026, 1)], tmp_path, cliente)
            baixar([Mes(2026, 1)], tmp_path, cliente)
        manifesto = json.loads(caminho.read_text(encoding="utf-8"))
        registro = manifesto["RESTRICAO_COFF_FOTOVOLTAICA_2026_01.parquet"]
        assert registro["bytes"] == len(b"conteudo-de-teste")
        assert len(registro["sha256"]) == 64
        assert len(chamadas) == 1

    def test_arquivo_alterado_e_baixado_de_novo(self, tmp_path):
        chamadas: list[str] = []
        with _cliente(b"original", chamadas) as cliente:
            baixar([Mes(2026, 1)], tmp_path, cliente)
            (tmp_path / Mes(2026, 1).arquivo).write_bytes(b"adulterado")
            baixar([Mes(2026, 1)], tmp_path, cliente)
        assert len(chamadas) == 2
        assert (tmp_path / Mes(2026, 1).arquivo).read_bytes() == b"original"

    def test_arquivo_grande_demais_para_e_nao_deixa_resto(self, tmp_path, monkeypatch):
        monkeypatch.setattr(ons, "LIMITE_DE_BYTES", 10)
        with _cliente(b"x" * 100, []) as cliente, pytest.raises(ArquivoGrandeDemais):
            baixar([Mes(2026, 1)], tmp_path, cliente)
        assert not list(tmp_path.glob("*.parquet")) and not list(tmp_path.glob("*.parcial"))

    def test_erro_http_propaga(self, tmp_path):
        transporte = httpx.MockTransport(lambda _: httpx.Response(404))
        with httpx.Client(transport=transporte) as cliente, pytest.raises(httpx.HTTPStatusError):
            baixar([Mes(2026, 1)], tmp_path, cliente)


class TestValidacao:
    def test_coluna_ausente_e_recusada(self, base):
        with pytest.raises(BaseInvalida, match="val_geracaoreferencia"):
            validar(base.drop(columns="val_geracaoreferencia"))

    def test_negativo_vira_zero_e_nulo_de_perda_vira_zero(self, base):
        sujo = base.copy()
        sujo.loc[0, "val_geracao"] = -3.0
        sujo.loc[1, "val_geracaonaorealizadaapurada"] = np.nan
        limpo = validar(sujo)
        assert limpo.loc[0, "val_geracao"] == 0.0
        assert limpo.loc[1, "val_geracaonaorealizadaapurada"] == 0.0

    def test_linha_repetida_e_recusada(self, base):
        with pytest.raises(BaseInvalida, match="repetidas"):
            validar(pd.concat([base, base.head(1)]))

    def test_ler_filtra_o_subsistema(self, base, tmp_path):
        outra = base.head(48).assign(id_subsistema="SE", id_ons="X1")
        pd.concat([base, outra]).to_parquet(tmp_path / Mes(2025, 1).arquivo)
        lido = ler(tmp_path, [Mes(2025, 1)])
        assert set(lido["id_subsistema"]) == {"NE"}
        assert len(lido) == len(base)
