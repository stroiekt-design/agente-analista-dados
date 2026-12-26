"""Linha de comando.

  python -m analista.cli "Qual canal gerou mais receita?"   # agente (precisa de ANTHROPIC_API_KEY)
  python -m analista.cli --preset "Receita por canal"        # análise pronta (sem chave)
  python -m analista.cli --listar                            # lista as análises prontas
"""

from __future__ import annotations

import argparse
import os

from .data import DEFAULT_CSV, load_dataset, schema_text
from .presets import PRESETS
from .sandbox import run_code


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Analista de dados de câmbio.")
    parser.add_argument("pergunta", nargs="?", help="pergunta em português")
    parser.add_argument("--preset", help="nome de uma análise pronta")
    parser.add_argument("--listar", action="store_true", help="lista as análises prontas e o esquema dos dados")
    parser.add_argument("--csv", default=str(DEFAULT_CSV), help="caminho do CSV")
    args = parser.parse_args(argv)

    if args.listar:
        print(schema_text(load_dataset(args.csv)))
        print("\nAnálises prontas:")
        for name in PRESETS:
            print(f"  - {name}")
        return 0

    if args.preset:
        if args.preset not in PRESETS:
            parser.error(f"preset desconhecido: {args.preset!r}. Use --listar.")
        result = run_code(PRESETS[args.preset], args.csv)
        print(result.output if result.ok else f"ERRO: {result.error}")
        if result.figure:
            print(f"\nGráfico salvo em: {result.figure}")
        return 0 if result.ok else 1

    if not args.pergunta:
        parser.error("informe uma pergunta, --preset ou --listar")
    if not os.getenv("ANTHROPIC_API_KEY"):
        parser.error("o agente precisa de ANTHROPIC_API_KEY. Sem chave, use --preset.")

    from .agent import DataAgent

    answer = DataAgent(args.csv).ask(args.pergunta)
    for i, step in enumerate(answer.steps, start=1):
        print(f"--- passo {i} ---\n{step.code}\n>>> {step.error or step.output}\n")
    print(answer.answer)
    for figure in answer.figures:
        print(f"\nGráfico salvo em: {figure}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
