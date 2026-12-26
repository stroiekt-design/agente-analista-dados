"""Camada semântica determinística: perguntas analíticas comuns viram um plano estruturado, sem LLM.

Por que existe: em produção, métricas de negócio precisam ser *governadas* (a mesma pergunta dá sempre o mesmo número,
auditável) e baratas. Este módulo resolve o núcleo previsível (contagens, somas, médias, extremos, percentuais,
rankings por dimensão, filtros por categoria e mês) a partir do esquema + um glossário configurável. O que não for
reconhecido com segurança **abstém** (devolve None) e o agente segue para o LLM. O código gerado roda no mesmo sandbox.
"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

MESES = ["janeiro", "fevereiro", "marco", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"]
STOP = set(
    """a o as os um uma uns umas de do da dos das no na nos nas em por para com sem e ou que qual quais quanto quantos quantas
    quanta me diga mostre calcule informe foi foram ser sao era eram tem teve tiveram houve fez fizeram feita feitas feito feitos
    realizada realizadas realizado realizados gerou gerado gerada aparece aparecem registrada registradas registrado registrados
    negociado negociada negociados cobrado cobrada cobrados existem existe existiram possui possuem apresenta registrou
    ao pelo pela pelos pelas ja ate cada sobre durante desde entre num numa nesse nessa neste nesta esse essa este esta isso isto
    seu sua seus suas como onde quando pois mas se nao sim muito muita pouco ficou ficaram deu deram esta estao estao
    reais real dolares dolar euros euro brl base dados tabela conjunto toda todo todas todos geral existe medio media
    percentual porcentagem proporcao qual quais total soma somou maior menor mais menos maximo minimo mediana desvio padrao""".split()
)
GENERIC = set("aconteceram aconteceu ocorreram ocorreu distintos distintas diferentes unicos unicas base operacao operacoes registro registros vez vezes unica unico mes meses ano dia dias valor apenas somente considerando".split())


def norm(text: str) -> str:
    t = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", t.replace("_", " ")).strip()


@dataclass
class Glossary:
    """Vocabulário de negócio. Cada empresa edita o seu (JSON); o padrão cobre o dataset de câmbio de exemplo."""

    metrics: dict[str, list[str]] = field(default_factory=dict)  # coluna -> apelidos
    default_agg: dict[str, str] = field(default_factory=dict)  # coluna -> sum|mean (usado em rankings sem verbo de agregação)
    dimensions: dict[str, list[str]] = field(default_factory=dict)  # coluna -> apelidos
    entity: str = "operacoes"  # o que uma linha representa (para "quantas operações")
    unavailable: list[str] = field(default_factory=list)  # conceitos sabidamente fora da base
    date_col: str | None = None

    @classmethod
    def load(cls, path: str | Path) -> Glossary:
        return cls(**json.loads(Path(path).read_text(encoding="utf-8")))


DEFAULT_GLOSSARY = Glossary(
    metrics={
        "receita_brl": ["receita", "ganho do banco", "resultado da instituicao"],
        "valor_brl": ["volume", "valor negociado", "valor em reais", "valor total em reais", "montante em reais"],
        "valor_moeda": ["valor em moeda", "valor na moeda"],
        "spread_pct": ["spread", "spread percentual"],
        "taxa_cliente": ["taxa do cliente", "taxa cliente"],
        "taxa_referencia": ["taxa de referencia", "taxa referencia"],
    },
    default_agg={"spread_pct": "mean", "taxa_cliente": "mean", "taxa_referencia": "mean"},
    dimensions={"canal": ["canal"], "moeda": ["moeda"], "cliente": ["cliente"], "natureza": ["natureza"], "tipo_operacao": ["tipo de operacao", "tipo"]},
    entity="operacoes",
    unavailable=[
        "lucro", "imposto", "custo", "idade", "saldo", "cpf", "cnpj", "endereco", "telefone", "email", "limite de credito",
        "funcionario", "salario", "inflacao", "rentabilidade", "previsao", "orcamento", "inadimplencia", "score",
    ],
    date_col="data",
)


@dataclass
class Plan:
    code: str
    describe: str  # frase curta sobre como foi calculado
    kind: str  # number | text
    refusal: str | None = None


class SemanticLayer:
    def __init__(self, df: pd.DataFrame, glossary: Glossary | None = None, enum_limit: int = 12):
        self.df = df
        self.g = glossary or DEFAULT_GLOSSARY
        self.cols = {norm(c): c for c in df.columns}
        self.enums: dict[str, dict[str, str]] = {}  # coluna -> {valor normalizado: valor original}
        for c in df.columns:
            if pd.api.types.is_numeric_dtype(df[c]) or pd.api.types.is_datetime64_any_dtype(df[c]):
                continue
            vals = df[c].dropna().astype(str).unique()
            if len(vals) <= enum_limit:
                self.enums[c] = {norm(v): v for v in vals}
        self.metric_alias: list[tuple[str, str]] = []  # (apelido normalizado, coluna)
        for col in df.columns:
            if pd.api.types.is_numeric_dtype(df[col]) and col != "id":
                self.metric_alias.append((norm(col), col))
        for col, aliases in self.g.metrics.items():
            if col in df.columns:
                self.metric_alias += [(norm(a), col) for a in aliases]
        self.metric_alias.sort(key=lambda t: -len(t[0]))

    # ---- utilidades -------------------------------------------------
    @staticmethod
    def _has(q: str, phrase: str) -> bool:
        return re.search(rf"(?<![a-z0-9]){re.escape(phrase)}(?![a-z0-9])", q) is not None

    def _filters(self, q: str) -> tuple[list[tuple[str, str]], list[str]]:
        used: list[str] = []
        flt: list[tuple[str, str]] = []
        for col, vals in self.enums.items():
            for nv, v in vals.items():
                if self._has(q, nv):
                    flt.append((col, v))
                    used.append(nv)
        m = re.search(r"\bcliente (\d+)\b", q)
        if m and "cliente" in self.df.columns:
            cand = [v for v in self.df["cliente"].astype(str).unique() if norm(v) == f"cliente {m.group(1)}"]
            if cand:
                flt.append(("cliente", cand[0]))
                used.append(m.group(0))
        return flt, used

    def _month(self, q: str) -> tuple[int | None, int | None]:
        month = next((i + 1 for i, m in enumerate(MESES) if self._has(q, m)), None)
        year = re.search(r"\b(20\d{2})\b", q)
        return month, int(year.group(1)) if year else None

    def _metric(self, q: str) -> tuple[str | None, str]:
        for alias, col in self.metric_alias:
            if self._has(q, alias):
                return col, alias
        if self._has(q, "valor"):  # "valor médio em reais" / "valor na moeda"
            if self._has(q, "reais") and "valor_brl" in self.df.columns:
                return "valor_brl", "valor"
            if (self._has(q, "moeda") or self._has(q, "estrangeira")) and "valor_moeda" in self.df.columns:
                return "valor_moeda", "valor"
        return None, ""

    def _dimension(self, q: str) -> str | None:
        m = re.search(r"\b(?:qual|que|quais)\s+(?:e\s+)?(?:o\s+|a\s+)?(.+?)\s+(?:tem|teve|fez|gerou|possui|apresenta|aparece|registra|concentra|ficou|houve|foi)\b", q)
        head = m.group(1) if m else ""
        for col, aliases in self.g.dimensions.items():
            for a in aliases:
                if self._has(head, norm(a)):
                    return col
        return None

    # ---- planejamento -------------------------------------------------
    def plan(self, question: str) -> Plan | None:
        q = norm(question)
        if any(re.search(rf"(?<![a-z0-9]){re.escape(norm(u))}", q) for u in self.g.unavailable):
            return Plan("", "", "text", refusal="Não é possível responder: esse conceito não existe na base (colunas: " + ", ".join(map(str, self.df.columns)) + ").")
        flt, used = self._filters(q)
        month, year = self._month(q)
        metric, metric_alias = self._metric(q)
        dim = self._dimension(q)
        entity = self.g.entity
        # "volume em USD / em dólares" = valor na moeda estrangeira, não em reais
        moedas = [v for c, v in flt if c == "moeda"]
        if (metric == "valor_brl" and moedas and "valor_moeda" in self.df.columns and not self._has(q, "reais")
                and (re.search(rf"(?<![a-z]){moedas[0].lower()}(?![a-z])", q) or self._has(q, "dolares") or self._has(q, "euros"))):
            metric = "valor_moeda"

        mask = ["True"]
        desc_f = []
        for col, val in flt:
            mask.append(f"(df[{col!r}] == {val!r})")
            desc_f.append(f"{col}={val}")
        dc = self.g.date_col
        if dc and dc in self.df.columns:
            if month:
                mask.append(f"(df[{dc!r}].dt.month == {month})")
                desc_f.append(f"mês={month}")
            if year:
                mask.append(f"(df[{dc!r}].dt.year == {year})")
                desc_f.append(f"ano={year}")
        sel = "df[" + " & ".join(mask) + "]" if len(mask) > 1 else "df"
        where = f" ({', '.join(desc_f)})" if desc_f else ""

        # sobras não explicadas -> abstém (o LLM decide)
        rest = q
        for tok in used + [metric_alias] + [norm(a) for al in self.g.dimensions.values() for a in al] + MESES:
            if tok:
                rest = rest.replace(tok, " ")
        words = [w for w in re.findall(r"[a-z]{3,}", rest) if w not in STOP and w not in GENERIC and w not in KNOWN]
        if words:
            return None

        has = lambda *ps: any(self._has(q, p) for p in ps)  # noqa: E731
        # ranking por dimensão: "qual canal tem a maior receita"
        if dim and has("maior", "menor", "mais", "menos", "maximo", "minimo"):
            fn = "idxmin" if has("menor", "menos", "minimo") else "idxmax"
            if metric is None and has("operacoes", "vezes", "registros", "aparece"):
                return Plan(f"print({sel}[{dim!r}].value_counts().{fn}())" if fn == "idxmax" else f"print({sel}[{dim!r}].value_counts().idxmin())",
                            f"{dim} com {'menos' if fn == 'idxmin' else 'mais'} operações{where}", "text")
            if metric is None:
                return None
            agg = "mean" if has("medio", "media", "por operacao") else ("sum" if has("total", "soma", "volume") else self.g.default_agg.get(metric, "sum"))
            return Plan(f"print({sel}.groupby({dim!r})[{metric!r}].{agg}().{fn}())", f"{dim} com {'menor' if fn == 'idxmin' else 'maior'} {agg} de {metric}{where}", "text")

        if has("percentual", "porcentagem", "proporcao") and metric is None:
            if flt or month:
                return Plan(f"print(round(len({sel}) / len(df) * 100, 2))", f"percentual de {entity}{where}", "number")
            return None

        if has("distintos", "diferentes", "unicos", "unicas") and has("clientes", "cliente"):
            return Plan(f"print(int({sel}['cliente'].nunique()))", f"clientes distintos{where}", "number")

        if has("desvio padrao"):
            agg = "std"
        elif has("mediana"):
            agg = "median"
        elif has("media", "medio", "media diaria"):
            agg = "mean"
        elif has("maior", "maximo", "maxima"):
            agg = "max"
        elif has("menor", "minimo", "minima"):
            agg = "min"
        elif has("soma", "somou", "total", "somatorio"):
            agg = "sum"
        else:
            agg = ""

        if metric and agg:
            ndig = 4 if metric in ("spread_pct", "taxa_cliente", "taxa_referencia") else 2
            return Plan(f"print(round({sel}[{metric!r}].{agg}(), {ndig}))", f"{agg} de {metric}{where}", "number")
        if metric and has("receita", "volume") and not agg:
            return Plan(f"print(round({sel}[{metric!r}].sum(), 2))", f"soma de {metric}{where}", "number")
        if metric is None and has("quantas", "quantos", "numero de", "total de", "contagem") and has(entity, "registros", "clientes"):
            if has("clientes") and not has("operacoes"):
                return None
            return Plan(f"print(len({sel}))", f"contagem de {entity}{where}", "number")
        return None


KNOWN: set[str] = set()
