import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace

from analista.agent import DataAgent
from analista.sandbox import run_code
from analista.trace import Tracer, summarize

ROOT = Path(__file__).resolve().parents[1]
CSV = ROOT / "data" / "cambio_sintetico.csv"


class UsageClient:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **kwargs):
        return SimpleNamespace(content=self.replies.pop(0), usage=SimpleNamespace(input_tokens=100, output_tokens=20))


def tool(code):
    return SimpleNamespace(type="tool_use", id="t", name="executar_python", input={"codigo": code})


def text(t):
    return SimpleNamespace(type="text", text=t)


def test_rastreio_registra_tokens_passos_e_violacoes(tmp_path):
    trace = tmp_path / "t.jsonl"
    client = UsageClient([tool("import os")], [tool("print(len(df))")], [text("800 operações.")])
    agent = DataAgent(CSV, client=client, out_dir=tmp_path / "out", tracer=Tracer(trace), semantic=False)
    result = agent.ask("Quantas operações?")

    assert result.input_tokens == 300 and result.output_tokens == 60 and result.seconds > 0
    entry = json.loads(trace.read_text(encoding="utf-8").splitlines()[0])
    assert entry["tokens_entrada"] == 300 and len(entry["passos"]) == 2
    assert entry["passos"][0]["erro"].startswith("Código recusado")
    summary = summarize(trace)
    assert summary["execucoes"] == 1 and summary["passos_com_erro"] == 1 and summary["taxa_termino"] == 1.0


def test_keyerror_sugere_coluna_parecida():
    r = run_code("df['receita']", CSV)
    assert not r.ok and "receita_brl" in r.error and "Colunas disponíveis" in r.error


def test_violacao_estrutural_e_marcada():
    r = run_code("df.query(\"@pd.io.common.os.system('true') == 0\")", CSV)
    assert not r.ok and r.violation


def test_presets_novos_executam(tmp_path):
    from analista.presets import PRESETS

    for name in ("Operações atípicas (z-score do spread)", "Regressão: receita ~ volume"):
        r = run_code(PRESETS[name], CSV, out_dir=tmp_path)
        assert r.ok, f"{name}: {r.error}"


def test_intervalo_de_wilson():
    spec = importlib.util.spec_from_file_location("run_eval", ROOT / "eval" / "run_eval.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["run_eval"] = mod
    spec.loader.exec_module(mod)
    lo, hi = mod.wilson(20, 25)
    assert 0.6 < lo < 0.8 < hi < 0.95
    assert mod.wilson(0, 0) == (0.0, 0.0)
    assert mod.wilson(10, 10)[1] == 1.0
