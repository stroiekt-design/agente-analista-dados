"""Limpeza determinística de dados sujos, antes de o agente ver a base.

Corrige o que é recuperável sem adivinhar: espaços e caixa em categorias, números com vírgula decimal ou separador de
milhar, datas em formatos misturados e linhas duplicadas exatas. O que NÃO é recuperável (nulos, valores absurdos,
ids repetidos com conteúdo diferente) não é alterado: vira aviso no relatório, que o agente recebe no prompt.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field

import pandas as pd

_ISO = re.compile(r"^\s*(\d{4})-(\d{2})-(\d{2})(?:[T ].*)?$")
_BR = re.compile(r"^\s*(\d{2})/(\d{2})/(\d{4})\s*$")
_THOUSANDS_DOT = re.compile(r"^-?\d{1,3}(\.\d{3})+$")
_NUMBER_JUNK = re.compile(r"[^\d,.\-]")
_NUMBER_SHAPE = re.compile(r"^\s*(R\$|US\$|\$|€)?\s*-?\s*[\d.,]*\d[\d.,]*\s*$")
MIN_SHARE = 0.9  # fração mínima de valores que precisa casar para converter uma coluna inteira


@dataclass
class RelatorioLimpeza:
    """O que foi corrigido e o que ficou como aviso."""

    linhas_antes: int = 0
    linhas_depois: int = 0
    duplicatas_removidas: int = 0
    colunas_numericas: list[str] = field(default_factory=list)
    colunas_data: list[str] = field(default_factory=list)
    categorias_unificadas: dict[str, dict[str, str]] = field(default_factory=dict)
    nulos: dict[str, int] = field(default_factory=dict)
    ids_conflitantes: int = 0
    valores_extremos: dict[str, int] = field(default_factory=dict)

    @property
    def alterou(self) -> bool:
        return bool(self.duplicatas_removidas or self.colunas_numericas or self.colunas_data or self.categorias_unificadas)

    def texto(self) -> str:
        """Resumo curto para o prompt do agente."""
        out: list[str] = []
        if self.duplicatas_removidas:
            out.append(f"{self.duplicatas_removidas} linhas duplicadas removidas")
        if self.colunas_numericas:
            out.append("colunas convertidas para número: " + ", ".join(self.colunas_numericas))
        if self.colunas_data:
            out.append("colunas convertidas para data: " + ", ".join(self.colunas_data))
        for col, mapping in self.categorias_unificadas.items():
            out.append(f"categorias unificadas em '{col}': {len(mapping)} grafias corrigidas")
        if self.nulos:
            out.append("AVISO, valores ausentes (não preenchidos): " + ", ".join(f"{c}={n}" for c, n in self.nulos.items()))
        if self.ids_conflitantes:
            out.append(f"AVISO, {self.ids_conflitantes} linhas com id repetido e conteúdo diferente (mantidas)")
        if self.valores_extremos:
            out.append("AVISO, valores muito acima da mediana (possível erro de digitação): " + ", ".join(f"{c}={n}" for c, n in self.valores_extremos.items()))
        return "; ".join(out)


def chave(texto: str) -> str:
    """Chave de comparação de categorias: sem acento, minúscula e com espaços colapsados."""
    decomposed = unicodedata.normalize("NFKD", str(texto).lower())
    return " ".join("".join(c for c in decomposed if not unicodedata.combining(c)).split())


def parse_numero(valor: object, ponto_decimal: bool = False) -> float | None:
    """Converte texto em número: "1.234,56", "1,234.56", "5,81", "R$ 10". None se não for número (ex.: "Cliente 030").

    "1.234" é ambíguo: milhar por padrão; com `ponto_decimal=True` (evidência da coluna inteira) é 1,234.
    """
    if valor is None or (isinstance(valor, float) and pd.isna(valor)):
        return None
    if isinstance(valor, int | float):
        return float(valor)
    if not _NUMBER_SHAPE.match(str(valor)):
        return None
    s = _NUMBER_JUNK.sub("", str(valor))
    if not s or s in {"-", ".", ","} or not re.search(r"\d", s):
        return None
    if "," in s and "." in s:
        decimal = "," if s.rfind(",") > s.rfind(".") else "."
        s = s.replace("." if decimal == "," else ",", "").replace(decimal, ".")
    elif "," in s:
        s = s.replace(",", ".")  # contexto brasileiro: vírgula sozinha é decimal
    elif not ponto_decimal and _THOUSANDS_DOT.match(s):
        s = s.replace(".", "")
    try:
        return float(s)
    except ValueError:
        return None


def parse_data(valor: object) -> pd.Timestamp | None:
    """Converte "2025-03-04" e "04/03/2025" (dia primeiro) em data. Outros formatos viram None, nunca um palpite."""
    if valor is None or (isinstance(valor, float) and pd.isna(valor)):
        return None
    if isinstance(valor, pd.Timestamp):
        return valor
    text = str(valor)
    m = _ISO.match(text)
    y, mo, d = (m.group(1), m.group(2), m.group(3)) if m else (None, None, None)
    if not m:
        b = _BR.match(text)
        if not b:
            return None
        d, mo, y = b.group(1), b.group(2), b.group(3)
    try:
        return pd.Timestamp(year=int(y), month=int(mo), day=int(d))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _share(values: pd.Series, parser) -> float:
    non_null = values.dropna()
    return sum(parser(v) is not None for v in non_null) / len(non_null) if len(non_null) else 0.0


def _ponto_e_decimal(values: pd.Series) -> bool:
    """O ponto é decimal na coluna, a menos que haja evidência de milhar (mais de um ponto, ou ponto antes de vírgula)."""
    for v in values.dropna().astype(str):
        if v.count(".") > 1 or ("," in v and "." in v and v.rfind(".") < v.rfind(",")):
            return False
    return True


def limpar(df: pd.DataFrame, max_categorias: int = 60) -> tuple[pd.DataFrame, RelatorioLimpeza]:
    """Devolve (df limpo, relatório). Não altera o df de entrada."""
    df = df.copy()
    df.columns = [str(c).strip() for c in df.columns]
    rel = RelatorioLimpeza(linhas_antes=len(df))

    for col in df.columns:
        s = df[col]
        if not (pd.api.types.is_object_dtype(s) or pd.api.types.is_string_dtype(s)):
            continue
        text = s.dropna().astype(str).str.strip()
        if text.empty:
            continue
        if _share(s, parse_data) >= MIN_SHARE and text.str.contains(r"\d{2,4}[-/]\d{2}[-/]\d{2,4}").mean() >= MIN_SHARE:
            df[col] = s.map(parse_data)
            rel.colunas_data.append(col)
        elif _share(s, parse_numero) >= MIN_SHARE:
            dec = _ponto_e_decimal(s)
            df[col] = pd.to_numeric(s.map(lambda v: parse_numero(v, dec)), errors="coerce")
            rel.colunas_numericas.append(col)
        elif text.nunique() <= max_categorias:
            groups: dict[str, Counter] = {}
            for raw in s.dropna().astype(str):
                groups.setdefault(chave(raw), Counter())[raw.strip()] += 1
            canon = {k: c.most_common(1)[0][0] for k, c in groups.items()}
            mapping = {raw: canon[chave(raw)] for raw in s.dropna().astype(str).unique() if raw != canon[chave(raw)]}
            if mapping:
                df[col] = s.map(lambda v: canon[chave(v)] if isinstance(v, str) else v)
                rel.categorias_unificadas[col] = mapping

    for col in rel.colunas_data:
        df[col] = pd.to_datetime(df[col])
    before = len(df)
    df = df.drop_duplicates().reset_index(drop=True)
    rel.duplicatas_removidas = before - len(df)
    rel.linhas_depois = len(df)

    if "id" in df.columns:
        rel.ids_conflitantes = int(df["id"].duplicated(keep=False).sum())
    rel.nulos = {c: int(n) for c, n in df.isna().sum().items() if n}
    for col in df.select_dtypes("number").columns:
        median = df[col].median()
        if median and median > 0:
            n = int((df[col] > 100 * median).sum())
            if n:
                rel.valores_extremos[col] = n
    return df, rel
