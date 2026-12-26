"""Gera `cambio_sujo.csv`: a mesma base sintética, estragada de forma realista mas recuperável.

Corrupções (semente fixa): datas em dois formatos, números em formato brasileiro com milhar e vírgula,
caixa/espaços/acentos em categorias e 2% de linhas duplicadas. O gabarito é a base limpa: `limpar()` deve
devolver exatamente `cambio_sintetico.csv`.

Uso: python data/make_dirty.py
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).parent
SEED = 7


def br(x: float, casas: int) -> str:
    s = f"{x:,.{casas}f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def sujar(clean: pd.DataFrame, seed: int = SEED) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    df = clean.copy()
    n = len(df)
    dates = pd.to_datetime(df["data"])
    use_br = rng.random(n) < 0.4
    df["data"] = [d.strftime("%d/%m/%Y") if b else d.strftime("%Y-%m-%d") for d, b in zip(dates, use_br, strict=True)]
    for col, casas in (("valor_moeda", 2), ("valor_brl", 2), ("receita_brl", 2), ("taxa_referencia", 4), ("taxa_cliente", 4)):
        pick = rng.random(n) < 0.35
        df[col] = [br(v, casas) if p else v for v, p in zip(df[col], pick, strict=True)]
    for col in ("moeda", "tipo_operacao", "canal", "natureza"):
        variant = rng.integers(0, 4, n)
        df[col] = [
            {0: v, 1: v.upper(), 2: f" {v} ", 3: v.capitalize()}[k] for v, k in zip(df[col], variant, strict=True)
        ]
    df["natureza"] = df["natureza"].str.replace("importacao", "importação", case=False).str.replace("exportacao", "exportação", case=False)
    dup = df.sample(frac=0.02, random_state=seed)
    return pd.concat([df, dup]).sample(frac=1, random_state=seed).reset_index(drop=True)


if __name__ == "__main__":
    clean = pd.read_csv(HERE / "cambio_sintetico.csv")
    out = sujar(clean)
    out.to_csv(HERE / "cambio_sujo.csv", index=False)
    print(f"{len(out)} linhas ({len(out) - len(clean)} duplicadas) em cambio_sujo.csv")
