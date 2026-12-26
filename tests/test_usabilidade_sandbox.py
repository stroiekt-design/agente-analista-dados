"""Construções legítimas de análise não podem ser recusadas; as perigosas continuam bloqueadas."""

import pytest

from analista.runner import UnsafeCode, validate_code


@pytest.mark.parametrize(
    "code",
    [
        "print(df.select_dtypes(include=[object]).columns.tolist())",
        "print(hasattr(df, 'canal'))",
        "print(type(df) == pd.DataFrame)",
        "code = 1\nprint(code)",
        "try:\n    1/0\nexcept ZeroDivisionError:\n    print('ok')",
        "print(df['cliente'].str.contains('__').sum())",
        "print(f'{df.valor_brl.sum():,.2f}')",
    ],
)
def test_construcoes_legitimas_passam(code):
    validate_code(code)


@pytest.mark.parametrize(
    "code",
    [
        "class A: pass",
        "print(df.__class__)",
        "print('__class__')",
        "print('{0.__class__}'.format(df))",
        "getattr(df, 'x')",
        "import os",
        "type(df).__mro__",
        "df.to_csv('x')",
    ],
)
def test_construcoes_perigosas_continuam_bloqueadas(code):
    with pytest.raises(UnsafeCode):
        validate_code(code)
