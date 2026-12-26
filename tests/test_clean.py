import pandas as pd
import pytest

from analista.clean import chave, limpar, parse_data, parse_numero
from analista.data import DEFAULT_CSV

DIRTY = DEFAULT_CSV.with_name("cambio_sujo.csv")


@pytest.fixture(scope="session", autouse=True)
def _base_suja():
    """A base suja é gerada de forma determinística (semente fixa) e não é versionada."""
    if not DIRTY.exists():
        import importlib.util

        spec = importlib.util.spec_from_file_location("make_dirty", DEFAULT_CSV.with_name("make_dirty.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        mod.sujar(pd.read_csv(DEFAULT_CSV)).to_csv(DIRTY, index=False)


@pytest.mark.parametrize(
    ("raw", "esperado"),
    [("1.234,56", 1234.56), ("1,234.56", 1234.56), ("5,81", 5.81), ("R$ 10,50", 10.5), ("1.234.567", 1234567.0), ("-3,2", -3.2), (7, 7.0)],
)
def test_parse_numero(raw, esperado):
    assert parse_numero(raw) == pytest.approx(esperado)


@pytest.mark.parametrize("raw", ["Cliente 030", "abc", "", "-", None, float("nan"), "1,2,x"])
def test_parse_numero_rejeita_o_que_nao_e_numero(raw):
    assert parse_numero(raw) is None


def test_ponto_ambiguo_depende_da_coluna():
    assert parse_numero("1.234") == 1234.0
    assert parse_numero("1.234", ponto_decimal=True) == 1.234


@pytest.mark.parametrize("raw", ["31/02/2025", "2025-13-01", "04-03-2025", "ontem", None])
def test_parse_data_nao_adivinha(raw):
    assert parse_data(raw) is None


def test_parse_data_dia_primeiro():
    assert parse_data("04/03/2025") == pd.Timestamp(2025, 3, 4)
    assert parse_data("2025-03-04") == pd.Timestamp(2025, 3, 4)


def test_recupera_a_base_limpa_a_partir_da_suja():
    clean = pd.read_csv(DEFAULT_CSV, parse_dates=["data"])
    got, rel = limpar(pd.read_csv(DIRTY))
    got = got.sort_values("id").reset_index(drop=True)
    assert rel.duplicatas_removidas == len(pd.read_csv(DIRTY)) - len(clean)
    assert len(got) == len(clean)
    for col in clean.columns:
        if clean[col].dtype == object or str(clean[col].dtype) == "str":
            assert got[col].map(chave).tolist() == clean[col].map(chave).tolist(), col
        else:
            pd.testing.assert_series_equal(got[col], clean[col], check_dtype=False, rtol=1e-9)


def test_nao_inventa_o_que_nao_recupera():
    df = pd.DataFrame({"id": [1, 1, 2], "v": ["10", None, "99999999"], "c": ["a", "a", "b"]})
    out, rel = limpar(df)
    assert rel.nulos == {"v": 1}
    assert rel.ids_conflitantes == 2
    assert out["v"].isna().sum() == 1
    assert "AVISO" in rel.texto()


def test_limpar_nao_altera_a_entrada():
    df = pd.DataFrame({"x": ["1,5", "2,5"]})
    limpar(df)
    assert df["x"].tolist() == ["1,5", "2,5"]
