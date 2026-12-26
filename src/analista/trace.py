"""Rastreamento (observabilidade) das execuções do agente em JSON Lines.

Cada pergunta gera uma linha com: pergunta, modelo, passos (código, erro, violações do sandbox),
tokens, latência e se terminou. Serve para depurar, medir custo e auditar tentativas bloqueadas.
Não guarda a resposta completa dos dados: só o código e mensagens de erro.
"""

from __future__ import annotations

import json
import time
from pathlib import Path


class Tracer:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def record(self, model: str | None, result) -> dict:
        entry = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "modelo": model,
            "pergunta": result.question,
            "terminou": result.finished,
            "passos": [
                {"codigo": s.code, "erro": s.error, "violacao": s.violation, "grafico": bool(s.figure)}
                for s in result.steps
            ],
            "tokens_entrada": result.input_tokens,
            "tokens_saida": result.output_tokens,
            "segundos": round(result.seconds, 3),
        }
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return entry


def summarize(path: str | Path) -> dict:
    """Agrega um arquivo de rastreio: execuções, taxa de término, erros, violações, tokens, latência."""
    rows = [json.loads(l) for l in Path(path).read_text(encoding="utf-8").splitlines() if l.strip()]
    steps = [s for r in rows for s in r["passos"]]
    secs = sorted(r["segundos"] for r in rows)
    return {
        "execucoes": len(rows),
        "taxa_termino": sum(r["terminou"] for r in rows) / len(rows) if rows else 0.0,
        "passos_por_pergunta": len(steps) / len(rows) if rows else 0.0,
        "passos_com_erro": sum(1 for s in steps if s["erro"]),
        "violacoes_sandbox": sum(1 for s in steps if s["violacao"]),
        "tokens_entrada": sum(r["tokens_entrada"] for r in rows),
        "tokens_saida": sum(r["tokens_saida"] for r in rows),
        "latencia_mediana_s": secs[len(secs) // 2] if secs else 0.0,
    }
