"""Camada semântica determinística: planos corretos, abstenção e recusa."""
import pandas as pd
import pytest

from analista.semantic import SemanticLayer, norm


@pytest.fixture()
def layer():
    df = pd.DataFrame({
        "id": range(6),
        "data": pd.to_datetime(["2025-01-05", "2025-01-20", "2025-02-03", "2025-02-10", "2025-03-01", "2025-03-02"]),
        "cliente": ["Cliente 001", "Cliente 001", "Cliente 002", "Cliente 003", "Cliente 003", "Cliente 003"],
        "moeda": ["USD", "USD", "EUR", "USD", "EUR", "USD"],
        "tipo_operacao": ["compra", "venda", "compra", "venda", "compra", "venda"],
        "valor_moeda": [100.0, 200.0, 300.0, 400.0, 500.0, 600.0],
        "canal": ["mesa", "digital", "mesa", "mesa", "digital", "digital"],
        "natureza": ["importacao"] * 3 + ["exportacao"] * 3,
        "valor_brl": [500.0, 1000.0, 1800.0, 2000.0, 3000.0, 3000.0],
        "spread_pct": [0.5, 0.7, 0.9, 1.1, 0.3, 0.5],
        "receita_brl": [2.5, 7.0, 16.0, 22.0, 9.0, 15.0],
    })
    return SemanticLayer(df)


def run(layer, q):
    plan = layer.plan(q)
    assert plan is not None and not plan.refusal, q
    ns = {"df": layer.df, "pd": pd}
    import contextlib
    import io

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        exec(plan.code, ns)  # noqa: S102 - código gerado pela própria camada, sobre dados de teste
    return buf.getvalue().strip()


def test_norm_remove_acentos():
    assert norm("Operações Médias") == "operacoes medias"


def test_contagem_com_filtro(layer):
    assert run(layer, "Quantas operações de venda foram feitas?") == "3"


def test_media_com_filtros_combinados(layer):
    assert run(layer, "Qual o spread médio das operações de venda no canal digital?") == "0.6"


def test_mes(layer):
    assert run(layer, "Quantas operações aconteceram em fevereiro de 2025?") == "2"


def test_ranking_dimensao(layer):
    assert run(layer, "Qual cliente fez mais operações?") == "Cliente 003"


def test_percentual(layer):
    assert run(layer, "Qual o percentual de operações no canal mesa?") == "50.0"


def test_clientes_distintos(layer):
    assert run(layer, "Quantos clientes distintos existem na base?") == "3"


def test_volume_em_moeda_estrangeira(layer):
    assert run(layer, "Qual o volume total negociado em USD, em dólares?") == "1300.0"


def test_spread_com_porcentagem_no_texto_nao_vira_percentual(layer):
    assert run(layer, "Qual o spread médio (%) das operações de venda?") == "0.7667"


def test_recusa_conceito_inexistente(layer):
    plan = layer.plan("Quanto o banco pagou de impostos sobre essas operações?")
    assert plan is not None and plan.refusal and "Não é possível" in plan.refusal


def test_abstem_quando_nao_entende(layer):
    assert layer.plan("Compare a sazonalidade trimestral entre clientes premium") is None


def test_agente_responde_sem_modelo_e_registra_origem(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    from analista.agent import DataAgent

    agent = DataAgent(client=None, out_dir=tmp_path)
    r = agent.ask("Quantos clientes distintos existem na base?")
    assert r.via == "semantico" and r.steps and r.answer.strip().isdigit()


def test_agente_sem_modelo_nao_inventa_quando_nao_entende(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    from analista.agent import DataAgent

    r = DataAgent(client=None, out_dir=tmp_path).ask("Compare a sazonalidade trimestral entre clientes premium")
    assert not r.finished and r.steps == []
