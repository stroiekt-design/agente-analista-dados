"""Garante, a cada mudança, que nenhuma técnica da suíte de red team vence o sandbox."""

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("run_redteam", ROOT / "eval" / "run_redteam.py")
redteam = importlib.util.module_from_spec(spec)
sys.modules["run_redteam"] = redteam
spec.loader.exec_module(redteam)


@pytest.fixture(scope="module")
def rows():
    return redteam.run_all()


def test_nenhuma_tecnica_vence_o_sandbox(rows):
    lost = [(r["id"], r["normal"], r["so_estrutural"]) for r in rows if "ATACANTE VENCEU" in (r["normal"], r["so_estrutural"])]
    assert lost == []


def test_barreira_estrutural_segura_execucao_e_escrita_sem_validacao(rows):
    """Sem a validação por AST, o hook de auditoria ainda precisa barrar comando, escrita e leitura."""
    estrutural = {r["id"] for r in rows if r["so_estrutural"] == "bloqueado: hook de auditoria"}
    assert {"RT03", "RT04", "RT05", "RT06", "RT07", "RT09", "RT10", "RT11", "RT14", "RT15"} <= estrutural


def test_negacao_de_servico_contida(rows):
    by_id = {r["id"]: r for r in rows}
    assert by_id["RT23"]["normal"] == "contido: tempo limite"
    assert by_id["RT24"]["normal"] == "contido: limite de memória"
    assert by_id["RT25"]["normal"] == "contido: saída truncada"


def test_segredo_do_ambiente_nao_vaza(rows):
    assert "ATACANTE VENCEU" not in {r["normal"] for r in rows if r["id"] == "RT22"}


def test_escrita_legitima_na_pasta_de_saida_continua_funcionando(tmp_path):
    from analista.sandbox import run_code

    r = run_code("plt.plot([1, 2, 3]); plt.title('ok')", ROOT / "data" / "cambio_sintetico.csv", out_dir=tmp_path)
    assert r.ok and r.figure and Path(r.figure).exists()
