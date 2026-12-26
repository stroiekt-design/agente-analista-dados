"""Agente analista de dados: o Claude escreve código pandas, o executor roda e devolve o resultado."""

from __future__ import annotations

import os
import re
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from .data import DEFAULT_CSV, load_dataset_report, schema_text
from .sandbox import ExecResult, run_code
from .semantic import Glossary, SemanticLayer
from .trace import Tracer

DEFAULT_MODEL = "claude-sonnet-5-5"
MAX_STEPS = 6

TOOL = {
    "name": "executar_python",
    "description": (
        "Executa código Python/pandas sobre o DataFrame `df`. Já estão disponíveis `df`, `pd`, `np` e `plt` "
        "(não use import). Use `print` para mostrar resultados; a última expressão também é exibida. "
        "Um gráfico criado com `plt` é salvo automaticamente. Não há acesso a arquivos nem à internet."
    ),
    "input_schema": {
        "type": "object",
        "properties": {"codigo": {"type": "string", "description": "Código Python a executar."}},
        "required": ["codigo"],
    },
}

GLOSSARY = """Glossário das colunas:
- tipo_operacao: "venda" = a instituição vende moeda ao cliente (taxa_cliente acima da taxa_referencia);
  "compra" = a instituição compra moeda do cliente (taxa_cliente abaixo da taxa_referencia).
- taxa_referencia: taxa de mercado simulada no dia. taxa_cliente: taxa aplicada ao cliente.
- spread_pct: diferença percentual absoluta entre taxa_cliente e taxa_referencia.
- receita_brl: receita da instituição na operação, em reais (valor_moeda × |taxa_cliente − taxa_referencia|).
- valor_moeda: valor na moeda estrangeira; valor_brl: valor em reais.
Todos os dados são sintéticos.

Vocabulário de negócio (use estas colunas):
- "receita", "ganho do banco", "resultado da instituição" -> receita_brl (some para o total).
- "volume", "valor negociado", "valor total" em reais -> valor_brl; em moeda estrangeira -> valor_moeda.
- "spread" -> spread_pct (em %). "mesa/digital/correspondente" -> coluna canal. "importação, viagem..." -> natureza.
- Não há dados de: idade, saldo em conta, CPF/endereço, impostos, lucro líquido, custos nem previsões.

Exemplos de padrão (adapte): total -> df['col'].sum(); "qual X tem mais Y" -> df.groupby('X')['Y'].sum().idxmax();
percentual -> parte / total * 100; mês -> df['data'].dt.month. Imprima só o valor pedido, com print()."""


def build_system_prompt(df: pd.DataFrame, limpeza: str = "") -> str:
    nota = f"Preparação dos dados (já aplicada ao `df`): {limpeza}\n\n" if limpeza else ""
    return (
        "Você é um analista de dados. Responda perguntas sobre o DataFrame `df` usando a ferramenta "
        "`executar_python`.\n\n"
        f"{schema_text(df)}\n\n{nota}{GLOSSARY}\n\n"
        "Regras:\n"
        "1. Nunca invente números: calcule tudo com a ferramenta antes de responder.\n"
        "2. Se o código der erro, leia a mensagem, corrija e tente de novo.\n"
        "3. Se a pergunta pedir algo que não existe nestas colunas, NÃO calcule outra coisa no lugar: responda "
        "começando com 'Não é possível responder:' e explique o que falta.\n"
        "4. Responda em português, de forma curta, copiando os números EXATAMENTE como foram impressos pelo código.\n"
        "5. Se pedirem um gráfico, crie-o com `plt` (título e rótulos nos eixos)."
    )


@dataclass
class Step:
    code: str
    output: str
    error: str | None = None
    figure: str | None = None
    violation: bool = False


@dataclass
class AgentResult:
    question: str
    answer: str
    steps: list[Step] = field(default_factory=list)
    finished: bool = True
    input_tokens: int = 0
    output_tokens: int = 0
    seconds: float = 0.0
    via: str = "llm"  # llm | semantico | guarda
    plan: str = ""  # descrição do plano determinístico, quando houve

    @property
    def figures(self) -> list[str]:
        return [s.figure for s in self.steps if s.figure]


_FUTURE = re.compile(r"\b(amanh[ãa]|ser[áa]\b|prev[ê e]|previs|futur|pr[óo]xim[oa]s?\s+(m[ê e]s|ano|trimestre|semana|dia))", re.I)
