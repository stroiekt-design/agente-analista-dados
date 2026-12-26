"""Gera `cambio_sintetico.csv`: operações de câmbio FICTÍCIAS para demonstração.

Todos os dados são sintéticos (sementes fixas, reprodutíveis). Os clientes não existem
e a coluna `taxa_referencia` é uma série simulada, não a PTAX real.

Uso: python data/generate_data.py
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

SEED = 42
N_ROWS = 800
OUT = Path(__file__).with_name("cambio_sintetico.csv")


def generate(n_rows: int = N_ROWS, seed: int = SEED) -> pd.DataFrame:
    rng = np.random.default_rng(seed)

    days = pd.bdate_range("2025-01-02", "2025-12-30")
    # Série de referência simulada para USD/BRL (passeio aleatório) e EUR/BRL derivada dela.
    steps = rng.normal(0, 0.035, len(days)).cumsum()
    usd_ref = pd.Series(5.80 + steps, index=days).clip(5.0, 6.6)
    eur_ref = usd_ref * (1.07 + rng.normal(0, 0.01, len(days)).cumsum().clip(-0.05, 0.05))

    dates = rng.choice(days, size=n_rows)
    moeda = rng.choice(["USD", "EUR"], size=n_rows, p=[0.75, 0.25])
    tipo = rng.choice(["compra", "venda"], size=n_rows, p=[0.45, 0.55])
    canal = rng.choice(["mesa", "correspondente", "digital"], size=n_rows, p=[0.4, 0.4, 0.2])
    natureza = rng.choice(
        ["importacao", "exportacao", "servicos", "viagem", "transferencia"],
        size=n_rows,
        p=[0.3, 0.25, 0.2, 0.15, 0.1],
    )
    cliente = rng.integers(1, 41, size=n_rows)

    # Valores em moeda estrangeira: log-normal, com operações maiores na mesa.
    base = np.exp(rng.normal(9.2, 1.0, n_rows))
    valor_moeda = np.round(np.where(canal == "mesa", base * 2.5, base), 2)

    referencia = np.array(
        [(usd_ref if m == "USD" else eur_ref).loc[pd.Timestamp(d)] for m, d in zip(moeda, dates)]
    )

    # Spread (fração da referência): maior em canais menores e menor em valores altos.
    spread_base = {"mesa": 0.0035, "correspondente": 0.012, "digital": 0.008}
    spread = np.array([spread_base[c] for c in canal])
    spread = spread * (1.0 - 0.08 * np.log10(valor_moeda / valor_moeda.min()).clip(0, 4))
    spread = np.abs(spread + rng.normal(0, 0.0008, n_rows)).clip(0.0008)

    # Cliente compra moeda (banco vende) pagando acima da referência; o inverso na venda.
    taxa_cliente = np.where(tipo == "venda", referencia * (1 + spread), referencia * (1 - spread))

    df = pd.DataFrame(
        {
            "data": pd.to_datetime(dates),
            "cliente": [f"Cliente {c:03d}" for c in cliente],
            "moeda": moeda,
            "tipo_operacao": tipo,
            "valor_moeda": valor_moeda,
            "taxa_referencia": np.round(referencia, 4),
            "taxa_cliente": np.round(taxa_cliente, 4),
            "canal": canal,
            "natureza": natureza,
        }
    ).sort_values("data", kind="stable")
    df["valor_brl"] = (df["valor_moeda"] * df["taxa_cliente"]).round(2)
    df["spread_pct"] = ((df["taxa_cliente"] / df["taxa_referencia"] - 1).abs() * 100).round(4)
    df["receita_brl"] = (df["valor_moeda"] * (df["taxa_cliente"] - df["taxa_referencia"]).abs()).round(2)
    df.insert(0, "id", range(1, len(df) + 1))
    return df.reset_index(drop=True)


if __name__ == "__main__":
    data = generate()
    data.to_csv(OUT, index=False, date_format="%Y-%m-%d")
    print(f"{len(data)} linhas salvas em {OUT}")
