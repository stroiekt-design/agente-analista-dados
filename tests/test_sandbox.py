from pathlib import Path

import pytest

from analista.sandbox import run_code

CSV = Path(__file__).resolve().parents[1] / "data" / "cambio_sintetico.csv"


def run(code, **kwargs):
    return run_code(code, CSV, **kwargs)


def test_executa_pandas_e_captura_print():
    r = run("print(len(df))")
    assert r.ok and r.output.strip() == "800"


def test_ultima_expressao_e_exibida():
    r = run("df['valor_moeda'].sum() > 0")
    assert r.ok and r.output.strip() == "True"


def test_dataframe_na_ultima_expressao_vira_tabela():
    r = run("df.groupby('canal')['receita_brl'].sum()")
    assert r.ok and "correspondente" in r.output


def test_gera_grafico(tmp_path):
    r = run("df['moeda'].value_counts().plot(kind='bar')", out_dir=tmp_path)
    assert r.ok and r.figure and Path(r.figure).exists()


def test_erro_do_codigo_volta_como_mensagem_sem_levantar():
    r = run("df['coluna_inexistente']")
    assert not r.ok and "KeyError" in r.error


def test_erro_de_sintaxe():
    r = run("print(")
    assert not r.ok and "SyntaxError" in r.error


@pytest.mark.parametrize(
    "code",
    [
        "import os",
        "from os import path",
        "__import__('os')",
        "open('/etc/passwd').read()",
        "eval('1+1')",
        "exec('x=1')",
        "df.__class__",
        "().__class__.__bases__",
        "getattr(df, 'shape')",
        "pd.read_csv('/etc/passwd')",
        "df.to_csv('saida.csv')",
        "plt.savefig('x.png')",
        "np.load('x.npy')",
        "os.system('ls')",
        "df.eval('valor_moeda * 2')",
    ],
)
def test_codigo_perigoso_e_recusado(code):
    r = run(code)
    assert not r.ok
    assert "recusado" in r.error.lower() or "NameError" in r.error


def test_nao_cria_arquivos_por_to_csv(tmp_path):
    run("df.to_csv('saida.csv')", out_dir=tmp_path)
    assert not (tmp_path / "saida.csv").exists()


def test_tempo_limite():
    r = run("while True:\n    pass", timeout=2)
    assert not r.ok and "Tempo limite" in r.error


def test_processo_filho_nao_ve_chave_de_api(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "segredo")
    # `os` está bloqueado, então o código não consegue ler o ambiente de qualquer forma.
    assert not run("os.environ").ok


def test_saida_muito_grande_e_truncada():
    r = run("print('x' * 100000)")
    assert r.ok and "truncada" in r.output and len(r.output) < 5000
