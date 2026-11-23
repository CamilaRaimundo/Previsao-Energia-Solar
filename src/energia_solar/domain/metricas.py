"""Métricas de previsão.

* **MAE**: erro médio absoluto, na unidade da série (MWh). É o que o operador
  entende: "erro de 900 MWh por hora".
* **RMSE**: pesa mais o erro grande, que é o que custa caro na operação.
* **nMAE**: MAE dividido pela média observada. Permite comparar regiões e
  anos de tamanhos diferentes.
* **Skill**: `1 - RMSE do modelo / RMSE da persistência`. Zero quer dizer
  "não ganha de repetir ontem"; negativo, que perde. É a métrica que separa
  modelo de enfeite em previsão de energia.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import ArrayLike


@dataclass(frozen=True)
class Erros:
    mae: float
    rmse: float
    nmae: float
    observacoes: int


def _pares(observado: ArrayLike, previsto: ArrayLike) -> tuple[np.ndarray, np.ndarray]:
    o = np.asarray(observado, dtype=float)
    p = np.asarray(previsto, dtype=float)
    if o.shape != p.shape:
        raise ValueError("observado e previsto precisam ter o mesmo tamanho")
    validos = ~(np.isnan(o) | np.isnan(p))
    if not validos.any():
        raise ValueError("nenhum par válido para avaliar")
    return o[validos], p[validos]


def avaliar(observado: ArrayLike, previsto: ArrayLike) -> Erros:
    o, p = _pares(observado, previsto)
    erro = p - o
    mae = float(np.mean(np.abs(erro)))
    media = float(np.mean(o))
    return Erros(
        mae=mae,
        rmse=float(np.sqrt(np.mean(erro**2))),
        nmae=mae / media if media else float("nan"),
        observacoes=int(o.size),
    )


def skill(modelo: Erros, referencia: Erros) -> float:
    if referencia.rmse == 0:
        raise ValueError("a referência não tem erro: skill indefinido")
    return 1 - modelo.rmse / referencia.rmse
