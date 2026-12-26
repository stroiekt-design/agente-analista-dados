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


_FUTURE = re.compile(r"\b(amanh[ãa]|ser[áa]\b|prev[êse]|previs|futur|pr[óo]xim[oa]s?\s+(m[êse]s|ano|trimestre|semana|dia))", re.I)
_NUM = re.compile(r"\d[\d.,]*")
FUTURE_REPLY = "Não é possível responder: a base contém apenas operações passadas e não permite previsões."


def number_variants(token: str) -> set[float]:
    """Interpretações numéricas de um token como '1.234.567,89', '1,234.5' ou '12345.6'."""
    t = token.rstrip(".,")
    out: set[float] = set()
    for dec, thou in ((".", ","), (",", ".")):
        u = t.replace(thou, "")
        if u.count(dec) <= 1:
            try:
                out.add(float(u.replace(dec, ".")))
            except ValueError:
                pass
    return out


def unsupported_numbers(answer: str, outputs: list[str]) -> list[str]:
    """Números da resposta que não aparecem (±0,1%) em nenhuma saída de execução. Ignora inteiros pequenos e anos."""
    seen: list[float] = [v for o in outputs for t in _NUM.findall(o) for v in number_variants(t)]
    bad = []
    for t in _NUM.findall(answer):
        vals = number_variants(t)
        if not vals or all(abs(v) < 100 or 1900 <= v <= 2100 for v in vals):
            continue
        if not any(abs(v - s) <= 1e-3 * max(abs(v), abs(s), 1e-9) for v in vals for s in seen):
            bad.append(t)
    return bad


def false_refusal_terms(text: str, df: pd.DataFrame, enum_limit: int = 12) -> list[str]:
    """Colunas ou valores categóricos que EXISTEM no DataFrame mas que a recusa cita como ausentes."""
    names = set(map(str, df.columns))
    for col in df.columns:
        if not pd.api.types.is_numeric_dtype(df[col]) and not pd.api.types.is_datetime64_any_dtype(df[col]):
            vals = df[col].dropna().unique()
            if len(vals) <= enum_limit:
                names |= set(map(str, vals))
    return sorted(n for n in names if re.search(rf"(?<![\w]){re.escape(n)}(?![\w])", text))


class DataAgent:
    def __init__(
        self,
        csv_path: str | Path = DEFAULT_CSV,
        client=None,
        model: str | None = None,
        max_steps: int = MAX_STEPS,
        out_dir: str | Path | None = None,
        timeout: float = 20.0,
        tracer: Tracer | None = None,
        semantic: bool = True,
        glossary: Glossary | None = None,
    ):
        if client is None and os.getenv("ANTHROPIC_API_KEY"):
            import anthropic

            client = anthropic.Anthropic()
        self.client = client  # None = modo sem modelo: só a camada semântica responde
        self.model = model or os.getenv("ANALISTA_MODEL", DEFAULT_MODEL)
        self.csv_path = Path(csv_path)
        self.df, self.limpeza = load_dataset_report(self.csv_path)
        self.system = build_system_prompt(self.df, self.limpeza.texto() if self.limpeza else "")
        self.semantic = SemanticLayer(self.df, glossary) if semantic else None
        self.max_steps = max_steps
        self.out_dir = Path(out_dir) if out_dir else Path(tempfile.mkdtemp(prefix="analista_"))
        self.timeout = timeout
        self.tracer = tracer

    def _execute(self, code: str) -> ExecResult:
        return run_code(code, self.csv_path, self.out_dir, timeout=self.timeout)

    def ask(self, question: str) -> AgentResult:
        started = time.perf_counter()
        result = self._ask(question)
        result.seconds = time.perf_counter() - started
        if self.tracer:
            self.tracer.record(self.model, result)
        return result

    def _ask(self, question: str) -> AgentResult:
        if _FUTURE.search(question):  # guarda determinística: a base é histórica
            return AgentResult(question, FUTURE_REPLY, [], True, 0, 0, via="guarda")
        if self.semantic is not None:
            plan = self.semantic.plan(question)
            if plan is not None and plan.refusal:
                return AgentResult(question, plan.refusal, [], True, 0, 0, via="guarda", plan="conceito fora da base")
            if plan is not None:
                res = self._execute(plan.code)
                if res.ok and res.output.strip():
                    out = res.output.strip()
                    step = Step(plan.code, out)
                    return AgentResult(question, out, [step], True, 0, 0, via="semantico", plan=plan.describe)
        if self.client is None:
            return AgentResult(question, "Não consegui responder de forma determinística e nenhum modelo está configurado.", [], False, 0, 0, via="guarda")
        messages: list[dict] = [{"role": "user", "content": question}]
        steps: list[Step] = []
        tokens_in = tokens_out = 0
        nudges = 0

        for _ in range(self.max_steps):
            response = self.client.messages.create(
                model=self.model, max_tokens=2000, system=self.system, tools=[TOOL], messages=messages
            )
            usage = getattr(response, "usage", None)
            tokens_in += getattr(usage, "input_tokens", 0) or 0
            tokens_out += getattr(usage, "output_tokens", 0) or 0
            messages.append({"role": "assistant", "content": response.content})

            tool_calls = [b for b in response.content if getattr(b, "type", "") == "tool_use"]
            if not tool_calls:
                text = "".join(b.text for b in response.content if getattr(b, "type", "") == "text").strip()
                refused = text.lower().startswith("não é possível")
                ran = bool(steps)  # já tentou executar (mesmo com erro)
                outs = [st.output for st in steps if st.error is None]
                if nudges < 2 and refused:
                    wrong = false_refusal_terms(text, self.df)
                    if wrong:  # recusa que cita como ausente algo que existe: o modelo desistiu cedo demais
                        nudges += 1
                        messages.append({"role": "user", "content": f"Isto está errado: {wrong} existem no DataFrame "
                                         f"(colunas: {', '.join(map(str, self.df.columns))}). Use executar_python para calcular a resposta."})
                        continue
                if nudges < 2 and not refused:
                    if not ran:  # nunca aceitar número sem execução
                        nudges += 1
                        messages.append({"role": "user", "content": "Você ainda não executou código. Use a ferramenta executar_python "
                                         "para calcular a resposta (ou responda 'Não é possível responder: ...' se os dados não permitem)."})
                        continue
                    bad = unsupported_numbers(text, outs)
                    if bad:  # número que não veio da execução: pedir correção uma vez
                        nudges += 1
                        messages.append({"role": "user", "content": f"Os números {bad} não aparecem na saída do código. "
                                         "Responda de novo copiando os valores exatamente como foram impressos."})
                        continue
                return AgentResult(question, text, steps, True, tokens_in, tokens_out)

            results = []
            for call in tool_calls:
                code = call.input.get("codigo", "")
                result = self._execute(code)
                steps.append(Step(code, result.output, result.error, result.figure, result.violation))
                body = result.output if result.ok else f"ERRO: {result.error}"
                if result.ok and result.figure:
                    body += "\n[gráfico gerado]"
                results.append(
                    {"type": "tool_result", "tool_use_id": call.id, "content": body or "(sem saída)", "is_error": not result.ok}
                )
            messages.append({"role": "user", "content": results})

        return AgentResult(
            question, "Não consegui concluir a análise dentro do limite de passos.", steps,
            finished=False, input_tokens=tokens_in, output_tokens=tokens_out,
        )
