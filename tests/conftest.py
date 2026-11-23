"""Base sintética no formato do ONS, para os testes não dependerem da internet.

Dados simulados: usinas com curva de sol, nuvem que persiste de um dia para
o outro e capacidade fixa. Cada teste injeta o defeito que quer provar.
"""

from __future__ import annotations

from collections.abc import Callable

import numpy as np
import pandas as pd
import pytest

from shared.semente import Semente


def _curva_do_sol(instantes: pd.DatetimeIndex) -> np.ndarray:
    hora = instantes.hour + instantes.minute / 60
    return np.clip(np.sin(np.pi * (hora - 5.5) / 12.5), 0.0, None)


def gerar_base(
    dias: int = 60,
    usinas: tuple[str, ...] = ("U1", "U2", "U3"),
    inicio: str = "2025-01-01",
    semente: int = 7,
    capacidade: float = 100.0,
) -> pd.DataFrame:
    rng = Semente(semente).numpy()
    instantes = pd.date_range(inicio, periods=dias * 48, freq="30min")
    # Nuvem do dia em AR(1): dia nublado tende a vir depois de dia nublado.
    ceu = np.empty(dias)
    ceu[0] = 0.8
    for d in range(1, dias):
        ceu[d] = np.clip(0.8 + 0.6 * (ceu[d - 1] - 0.8) + rng.normal(0, 0.12), 0.2, 1.0)
    fator = _curva_do_sol(instantes) * np.repeat(ceu, 48)
    partes = []
    for i, usina in enumerate(usinas):
        tamanho = capacidade * (1 + 0.5 * i)
        referencia = fator * tamanho * rng.uniform(0.97, 1.03, size=len(instantes))
        partes.append(
            pd.DataFrame(
                {
                    "id_subsistema": "NE",
                    "id_estado": "BA",
                    "nom_usina": f"Conjunto {usina}",
                    "id_ons": usina,
                    "din_instante": instantes,
                    "val_geracao": referencia,
                    "val_disponibilidade": tamanho,
                    "val_geracaoreferencia": referencia,
                    "cod_razaorestricao": pd.array([pd.NA] * len(instantes), dtype="string"),
                    "val_geracaonaorealizadaapurada": 0.0,
                }
            )
        )
    return pd.concat(partes, ignore_index=True)


@pytest.fixture
def base() -> pd.DataFrame:
    return gerar_base()


@pytest.fixture(scope="session")
def fabrica() -> Callable[..., pd.DataFrame]:
    return gerar_base
