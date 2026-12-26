import pandas as pd
import pytest
from fastapi.testclient import TestClient

from analista.api import app
from analista.data import DatasetError, load_dataset

client = TestClient(app)


def test_health_e_presets():
    h = client.get("/health").json()
    assert h["status"] == "ok" and h["rows"] > 0
    assert len(client.get("/presets").json()) >= 7


def test_preset_roda_e_devolve_figura_quando_ha():
    r = client.post("/presets/Regressão: receita ~ volume")
    assert r.status_code == 200 and r.json()["ok"]


def test_preset_inexistente_404_e_ask_sem_chave_usa_camada_semantica(monkeypatch):
    from analista.api import agent

    assert client.post("/presets/nao-existe").status_code == 404
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    agent.cache_clear()
    r = client.post("/ask", json={"question": "Quantos clientes distintos existem na base?"})
    assert r.status_code == 200 and r.json()["via"] == "semantico"
    r = client.post("/ask", json={"question": "Quanto o banco pagou de impostos sobre essas operações?"})
    assert r.status_code == 200 and "Não é possível" in r.json()["answer"]
    agent.cache_clear()
    assert client.post("/ask", json={"question": ""}).status_code == 422


def test_csv_invalido_gera_erro_claro(tmp_path):
    with pytest.raises(DatasetError):
        load_dataset(tmp_path / "nao_existe.csv")
    vazio = tmp_path / "v.csv"
    vazio.write_text("a,b\n")
    with pytest.raises(DatasetError):
        load_dataset(vazio)
    grande = tmp_path / "g.csv"
    pd.DataFrame({"a": range(1000)}).to_csv(grande, index=False)
    with pytest.raises(DatasetError):
        load_dataset(grande, max_mb=0.0001)


def test_run_code_nao_levanta_com_csv_nao_utf8(tmp_path):
    from analista.sandbox import run_code

    p = tmp_path / "l1.csv"
    p.write_bytes("nome,valor\nJoão,1\nMaría,2\n".encode("latin-1"))
    r = run_code("print(len(df))", p, isolate_network=False)
    assert isinstance(r.ok, bool)  # nunca levanta
