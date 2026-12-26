"""Carregamento do dataset e descrição do esquema para o prompt do agente."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

DEFAULT_CSV = Path(__file__).resolve().parents[2] / "data" / "cambio_sintetico.csv"
DATE_COLUMNS = ("data",)


MAX_CSV_MB = 50
MAX_COLUMNS = 200


class DatasetError(ValueError):
    """CSV ausente, grande demais, vazio ou malformado."""


def load_dataset(path: str | Path = DEFAULT_CSV, max_mb: float = MAX_CSV_MB, clean: bool = True) -> pd.DataFrame:
    """Lê o CSV (validado) e, por padrão, aplica a limpeza determinística de `clean.limpar` (formatos, grafias, duplicatas)."""
    return load_dataset_report(path, max_mb, clean)[0]


def load_dataset_report(path: str | Path = DEFAULT_CSV, max_mb: float = MAX_CSV_MB, clean: bool = True):
    """Como `load_dataset`, mas devolve também o `RelatorioLimpeza` (None se `clean=False`)."""
    p = Path(path)
    if not p.is_file():
        raise DatasetError(f"arquivo não encontrado: {p}")
    if p.stat().st_size > max_mb * 1024 * 1024:
        raise DatasetError(f"CSV com mais de {max_mb} MB; reduza ou amostre antes de analisar")
    try:
        header = pd.read_csv(p, nrows=0)
        if not 1 <= len(header.columns) <= MAX_COLUMNS:
            raise DatasetError(f"número de colunas inválido: {len(header.columns)}")
        present = [c for c in DATE_COLUMNS if c in header.columns]
        df = pd.read_csv(p, parse_dates=present)
    except (pd.errors.ParserError, pd.errors.EmptyDataError, UnicodeDecodeError) as exc:
        raise DatasetError(f"CSV malformado: {exc}") from exc
    if df.empty:
        raise DatasetError("CSV sem linhas de dados")
    if not clean:
        return df, None
    from .clean import limpar

    return limpar(df)


def schema_text(df: pd.DataFrame, max_examples: int = 4, enum_limit: int = 12) -> str:
    """Descreve colunas, tipos e valores de exemplo (sem enviar o dataset inteiro ao modelo)."""
    lines = [f"DataFrame `df` com {len(df)} linhas e {len(df.columns)} colunas."]
    for col in df.columns:
        series = df[col]
        if pd.api.types.is_datetime64_any_dtype(series):
            info = f"datas de {series.min():%Y-%m-%d} a {series.max():%Y-%m-%d}"
        elif pd.api.types.is_numeric_dtype(series):
            info = f"mín {series.min():g}, máx {series.max():g}"
        else:
            values = series.dropna().unique()
            if len(values) <= enum_limit:  # categórica pequena: lista todos (evita valor inexistente/mal escrito)
                info = f"{len(values)} valores possíveis: " + ", ".join(f"'{v}'" for v in sorted(map(str, values)))
            else:
                shown = ", ".join(map(str, values[:max_examples]))
                info = f"{len(values)} valores distintos, ex.: {shown}"
        lines.append(f"- {col} ({series.dtype}): {info}")
    return "\n".join(lines)
