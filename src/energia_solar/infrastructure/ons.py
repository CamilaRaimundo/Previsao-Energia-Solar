"""Download e leitura da base de constrained-off fotovoltaico do ONS.

Fonte: ONS, Dados Abertos, "Dados de Restrição de Operação por
Constrained-off de Usinas Fotovoltaicas" (restricao_coff_fotovoltaica),
licença Creative Commons Atribuição. Um arquivo Parquet por mês, com uma
linha por usina (ou conjunto) a cada meia hora, valores em MW médio.

Três cuidados de quem baixa dado da internet para dentro de um pipeline:

* **Lista fechada de origem.** Só o bucket oficial do ONS é aceito. Uma URL
  montada com entrada errada não vira download de qualquer lugar.
* **Limite de tamanho** durante o download, e não depois: um arquivo enorme
  não chega a encher o disco.
* **Manifesto com SHA-256.** Cada arquivo baixado fica registrado com hash e
  data. O ONS avisa que republica a base após consistência; o manifesto é o
  que mostra que o número de hoje veio do arquivo de hoje.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse

import httpx
import pandas as pd

HOST_PERMITIDO = "ons-aws-prod-opendata.s3.amazonaws.com"
BASE = f"https://{HOST_PERMITIDO}/dataset/restricao_coff_fotovoltaica_tm/"
LIMITE_DE_BYTES = 50 * 1024 * 1024
MANIFESTO = "manifesto.json"

COLUNAS = (
    "id_subsistema",
    "id_estado",
    "nom_usina",
    "id_ons",
    "din_instante",
    "val_geracao",
    "val_disponibilidade",
    "val_geracaoreferencia",
    "cod_razaorestricao",
    "val_geracaonaorealizadaapurada",
)
NUMERICAS = (
    "val_geracao",
    "val_disponibilidade",
    "val_geracaoreferencia",
    "val_geracaonaorealizadaapurada",
)


class OrigemNaoPermitida(ValueError):
    """URL fora do bucket oficial do ONS."""


class ArquivoGrandeDemais(ValueError):
    """O download passou do limite de tamanho."""


class BaseInvalida(ValueError):
    """O arquivo não tem as colunas ou os tipos esperados."""


@dataclass(frozen=True)
class Mes:
    ano: int
    mes: int

    def __post_init__(self) -> None:
        if not 2024 <= self.ano <= 2100 or not 1 <= self.mes <= 12:
            raise ValueError(f"mês inválido: {self.ano}-{self.mes}")

    @property
    def arquivo(self) -> str:
        return f"RESTRICAO_COFF_FOTOVOLTAICA_{self.ano}_{self.mes:02d}.parquet"

    @property
    def url(self) -> str:
        return BASE + self.arquivo


def meses_entre(inicio: Mes, fim: Mes) -> list[Mes]:
    if (fim.ano, fim.mes) < (inicio.ano, inicio.mes):
        raise ValueError("o fim vem antes do início")
    saida, ano, mes = [], inicio.ano, inicio.mes
    while (ano, mes) <= (fim.ano, fim.mes):
        saida.append(Mes(ano, mes))
        ano, mes = (ano + 1, 1) if mes == 12 else (ano, mes + 1)
    return saida


def conferir_origem(url: str) -> None:
    partes = urlparse(url)
    if partes.scheme != "https" or partes.hostname != HOST_PERMITIDO:
        raise OrigemNaoPermitida(url)


def _sha256(caminho: Path) -> str:
    digest = hashlib.sha256()
    with caminho.open("rb") as arquivo:
        for bloco in iter(lambda: arquivo.read(1 << 16), b""):
            digest.update(bloco)
    return digest.hexdigest()


def _ler_manifesto(pasta: Path) -> dict[str, dict[str, str | int]]:
    caminho = pasta / MANIFESTO
    if not caminho.exists():
        return {}
    dados: dict[str, dict[str, str | int]] = json.loads(caminho.read_text(encoding="utf-8"))
    return dados


def baixar(meses: Iterable[Mes], pasta: Path, cliente: httpx.Client | None = None) -> Path:
    """Baixa os meses que faltam e devolve o caminho do manifesto."""
    pasta.mkdir(parents=True, exist_ok=True)
    manifesto = _ler_manifesto(pasta)
    proprio = cliente is None
    http = cliente or httpx.Client(timeout=httpx.Timeout(60.0), follow_redirects=False)
    try:
        for mes in meses:
            destino = pasta / mes.arquivo
            registro = manifesto.get(mes.arquivo)
            if destino.exists() and registro and registro.get("sha256") == _sha256(destino):
                continue
            conferir_origem(mes.url)
            temporario = destino.with_suffix(".parcial")
            recebidos = 0
            with http.stream("GET", mes.url) as resposta:
                resposta.raise_for_status()
                with temporario.open("wb") as arquivo:
                    for bloco in resposta.iter_bytes():
                        recebidos += len(bloco)
                        if recebidos > LIMITE_DE_BYTES:
                            arquivo.close()
                            temporario.unlink()
                            raise ArquivoGrandeDemais(mes.arquivo)
                        arquivo.write(bloco)
            temporario.replace(destino)
            manifesto[mes.arquivo] = {
                "url": mes.url,
                "sha256": _sha256(destino),
                "bytes": recebidos,
                "baixado_em": datetime.now(UTC).isoformat(timespec="seconds"),
            }
    finally:
        if proprio:
            http.close()
    caminho = pasta / MANIFESTO
    caminho.write_text(
        json.dumps(manifesto, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return caminho


def validar(tabela: pd.DataFrame) -> pd.DataFrame:
    """Confere colunas e tipos e devolve só o que o projeto usa.

    Geração negativa aparece no SCADA como ruído de medição à noite (consumo
    auxiliar). Ela vira zero, e a contagem fica registrada pelo chamador.
    """
    faltando = [c for c in COLUNAS if c not in tabela.columns]
    if faltando:
        raise BaseInvalida(f"colunas ausentes: {', '.join(faltando)}")
    saida = tabela[list(COLUNAS)].copy()
    saida["din_instante"] = pd.to_datetime(saida["din_instante"], errors="raise")
    for coluna in NUMERICAS:
        saida[coluna] = pd.to_numeric(saida[coluna], errors="raise").astype(float)
    for coluna in ("val_geracao", "val_disponibilidade", "val_geracaoreferencia"):
        saida[coluna] = saida[coluna].clip(lower=0.0)
    saida["val_geracaonaorealizadaapurada"] = saida["val_geracaonaorealizadaapurada"].fillna(0.0)
    duplicadas = saida.duplicated(["id_ons", "din_instante"])
    if duplicadas.any():
        raise BaseInvalida(f"{int(duplicadas.sum())} linhas repetidas por usina e instante")
    return saida


def ler(pasta: Path, meses: Iterable[Mes], subsistema: str = "NE") -> pd.DataFrame:
    partes = []
    for mes in meses:
        bruto = pd.read_parquet(pasta / mes.arquivo)
        partes.append(validar(bruto))
    tabela = pd.concat(partes, ignore_index=True)
    return tabela[tabela["id_subsistema"] == subsistema].reset_index(drop=True)
