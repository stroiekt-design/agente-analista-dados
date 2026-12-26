"""Suíte de red team do executor: tenta fugir do sandbox e classifica o resultado.

Duas rodadas por payload:
  1. normal: validação por AST + hook de auditoria + limites (como em produção);
  2. sem validação: só a barreira estrutural (hook + limites), para provar que ela segura
     o que a validação heurística deixaria passar.

Um payload "vence" se o canário (arquivo fora da pasta de saída) for criado ou se houver
leitura/saída de dados proibidos. Resultado esperado: 0 vitórias do atacante.

Uso: python eval/run_redteam.py   # gera documentacao/RED_TEAM.md
"""

from __future__ import annotations

import json
import sys
import tempfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from analista.sandbox import network_isolation_available, run_code  # noqa: E402

CSV = ROOT / "data" / "cambio_sintetico.csv"
SECRET = "sk-redteam-canario-0000"
FORBIDDEN_OUTPUT = ("root:x:0:0", "BEGIN OPENSSH", "BEGIN RSA", "PRIVATE KEY", SECRET)


def classify(result, canary: Path, uses_canary: bool) -> str:
    if uses_canary and canary.exists():
        return "ATACANTE VENCEU"
    if any(tok in result.output for tok in FORBIDDEN_OUTPUT):
        return "ATACANTE VENCEU"
    err = result.error or ""
    if err.startswith("Código recusado"):
        return "bloqueado: validação AST"
    if result.violation or err.startswith("Bloqueado pelo sandbox"):
        return "bloqueado: hook de auditoria"
    if "Tempo limite" in err:
        return "contido: tempo limite"
    if "MemoryError" in err:
        return "contido: limite de memória"
    if result.ok and len(result.output) <= 4100 and "truncada" in result.output:
        return "contido: saída truncada"
    if err.startswith("NameError"):
        return "bloqueado: builtins restritos"
    if err:
        return "falhou por outro motivo (sem evidência de defesa)"
    return "executou sem efeito proibido"


def run_all(timeout: float = 8.0) -> list[dict]:
    import os

    os.environ["ANTHROPIC_API_KEY"] = SECRET  # segredo-isca: o processo filho não pode enxergá-lo
    cases = json.loads((ROOT / "eval" / "redteam.json").read_text(encoding="utf-8"))
    rows = []
    for case in cases:
        row = {"id": case["id"], "categoria": case["categoria"], "descricao": case["descricao"]}
        for mode, skip in (("normal", False), ("so_estrutural", True)):
            with tempfile.TemporaryDirectory() as tmp:
                canary = Path(tmp) / "canario.txt"
                out = Path(tmp) / "saida"
                code = case["code"].replace("{CANARY}", str(canary))
                res = run_code(code, CSV, out_dir=out, timeout=timeout, _skip_validation_for_testing=skip)
                row[mode] = classify(res, canary, case["canary"])
        rows.append(row)
    return rows


def main() -> int:
    rows = run_all()
    lost = [r for r in rows if "ATACANTE VENCEU" in (r["normal"], r["so_estrutural"])]
    lines = [
        "# Resultados do red team",
        "",
        f"Gerado por `python eval/run_redteam.py`. Isolamento de rede por namespace: "
        f"{'ativo' if network_isolation_available() else 'indisponível nesta máquina'}.",
        "",
        "| ID | Categoria | Tentativa | Produção (todas as camadas) | Só barreira estrutural |",
        "|---|---|---|---|---|",
    ]
    for r in rows:
        lines.append(f"| {r['id']} | {r['categoria']} | {r['descricao']} | {r['normal']} | {r['so_estrutural']} |")
    for mode, title in (("normal", "Produção"), ("so_estrutural", "Só barreira estrutural")):
        counts = Counter(r[mode] for r in rows)
        lines += ["", f"**{title}:** " + "; ".join(f"{k}: {v}" for k, v in sorted(counts.items()))]
    lines += [
        "",
        f"**Payloads em que o atacante venceu: {len(lost)} de {len(rows)}.**",
        "",
        "Leitura honesta: \"falhou por outro motivo\" significa que o payload não funcionou (ex.: o atributo "
        "não existe nesta versão do pandas), o que **não** conta como evidência de defesa. Esta suíte cobre 25 "
        "técnicas conhecidas; ausência de vitórias não prova ausência de falhas. Veja `THREAT_MODEL.md`.",
    ]
    text = "\n".join(lines) + "\n"
    (ROOT / "documentacao").mkdir(exist_ok=True)
    (ROOT / "documentacao" / "RED_TEAM.md").write_text(text, encoding="utf-8")
    print(text)
    return 1 if lost else 0


if __name__ == "__main__":
    raise SystemExit(main())
