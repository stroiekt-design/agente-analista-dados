"""Procura um número esperado dentro de um texto, aceitando formato brasileiro e inglês."""

from __future__ import annotations

import re

_NUMBER = re.compile(r"-?\d[\d.,]*\d|-?\d")


def candidate_values(token: str) -> set[float]:
    """Interpretações possíveis de um número escrito como texto.

    "1.234,56" e "1,234.56" têm uma só leitura. "1.234" e "1,234" são ambíguos
    (milhar ou decimal), então devolvem as duas.
    """
    token = token.strip().rstrip(".,")
    values: set[float] = set()

    def add(text: str) -> None:
        try:
            values.add(float(text))
        except ValueError:
            pass

    has_dot, has_comma = "." in token, "," in token
    if has_dot and has_comma:
        decimal = "." if token.rfind(".") > token.rfind(",") else ","
        thousands = "," if decimal == "." else "."
        add(token.replace(thousands, "").replace(decimal, "."))
    elif has_dot or has_comma:
        sep = "." if has_dot else ","
        parts = token.split(sep)
        if len(parts) > 2:
            add(token.replace(sep, ""))  # só pode ser separador de milhar
        else:
            add(token.replace(sep, "."))  # decimal
            if len(parts[1]) == 3:
                add(token.replace(sep, ""))  # ou milhar
    else:
        add(token)
    return values


def number_in_text(text: str, expected: float, rel_tol: float = 0.005, abs_tol: float = 0.011) -> bool:
    """True se algum número do texto estiver dentro da tolerância de `expected`."""
    tolerance = max(abs_tol, abs(expected) * rel_tol)
    return any(
        abs(value - expected) <= tolerance
        for token in _NUMBER.findall(text)
        for value in candidate_values(token)
    )
