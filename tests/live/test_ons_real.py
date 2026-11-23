"""Confere, contra o ONS de verdade, que o formato da base não mudou.

Marcado como `live`: precisa de internet e fica fora do CI rápido. Roda com
`uv run pytest -m live p7-previsao-energia-solar`.
"""

from __future__ import annotations

import pandas as pd
import pytest

from energia_solar.infrastructure.ons import Mes, baixar, validar


@pytest.mark.live
def test_um_mes_real_baixa_e_passa_na_validacao(tmp_path):
    mes = Mes(2026, 1)
    baixar([mes], tmp_path)
    tabela = validar(pd.read_parquet(tmp_path / mes.arquivo))
    assert {"NE", "SE"} & set(tabela["id_subsistema"])
    assert set(tabela["din_instante"].dt.minute.unique()) <= {0, 30}
    assert (tabela["val_geracaoreferencia"] >= 0).all()
