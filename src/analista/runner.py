"""Executor isolado de código pandas.

Roda em um processo separado (`python -I runner.py`), lê um JSON da entrada padrão e
escreve o resultado como uma linha JSON prefixada por `@@RESULT@@`.

Este arquivo é autocontido de propósito (só usa a biblioteca padrão, pandas, numpy e
matplotlib), para funcionar com `python -I`, que ignora variáveis de ambiente e o
diretório do script.

Defesa em camadas (ver documentacao/THREAT_MODEL.md):
  1. validação por AST (heurística, barata, dá mensagens úteis ao agente);
  2. builtins restritos;
  3. limites de recursos do sistema operacional (CPU, memória, arquivos);
  4. **hook de auditoria** (`sys.addaudithook`): barreira estrutural que bloqueia execução de
     processos, rede, ctypes e escritas/leituras fora de áreas permitidas, mesmo que o código
     passe pela validação (a lição da CVE-2024-12366: filtrar é insuficiente, é preciso isolar);
  5. no sandbox.py: ambiente sem segredos e, quando disponível, namespace de rede isolado.

Limite honesto: isto NÃO substitui um contêiner/VM. Hooks de auditoria rodam no mesmo processo
e não protegem contra falhas de memória do interpretador. Para código não confiável, use
isolamento do sistema operacional.
"""

from __future__ import annotations

import ast
import builtins as _builtins
import contextlib
import difflib
import io
import json
import os
import re
import sys
import uuid
from pathlib import Path
from typing import Any

MARKER = "@@RESULT@@"
MAX_OUTPUT = 4000

ALLOWED_BUILTINS = [
    "abs", "all", "any", "bool", "dict", "divmod", "enumerate", "filter", "float", "int",
    "isinstance", "len", "list", "map", "max", "min", "pow", "print", "range", "reversed",
    "round", "set", "sorted", "str", "sum", "tuple", "zip", "True", "False", "None",
    "type", "object", "hasattr", "callable", "iter", "next", "repr", "frozenset", "ord", "chr",
    "Exception", "ValueError", "KeyError", "TypeError", "ZeroDivisionError", "IndexError",
    "AttributeError", "ArithmeticError", "StopIteration", "RuntimeError", "NameError",
    "OverflowError", "LookupError",
]

BLOCKED_NAMES = {
    "super", "classmethod", "staticmethod", "property",
    "exec", "eval", "compile", "open", "input", "globals", "locals", "vars", "getattr",
    "setattr", "delattr", "breakpoint", "exit", "quit", "help", "memoryview",
    "os", "sys", "subprocess", "importlib", "builtins", "socket", "shutil", "pathlib",
    "ctypes", "pickle", "marshal", "posix", "nt", "io", "tempfile", "inspect", "gc",
}
# `type`, `object`, `hasattr` e `code` são inofensivos aqui: atributos iniciados por `_` (`__class__`,
# `__mro__`, `__subclasses__`...) continuam proibidos e o hook de auditoria é a barreira estrutural.
_DUNDER_STRING = re.compile(r"__[A-Za-z]\w*__")

# Atributos que leem/escrevem arquivos ou executam código dinamicamente.
BLOCKED_ATTRS = {
    "eval", "to_csv", "to_excel", "to_pickle", "to_parquet", "to_json", "to_sql", "to_feather",
    "to_hdf", "to_html", "to_latex", "to_xml", "to_clipboard", "to_orc", "to_stata", "to_gbq",
    "load", "save", "savez", "savetxt", "loadtxt", "genfromtxt", "fromfile", "tofile",
    "savefig", "system", "popen", "mro", "subclasses",
    # caminhos clássicos para chegar ao módulo `os` a partir de pandas/numpy (ex.: pd.io.common.os.system)
    "os", "sys", "subprocess", "builtins", "importlib", "ctypes", "ctypeslib", "shutil", "socket",
    "spawn", "spawnv", "execv", "execve", "execl", "execvp", "fork", "forkpty", "kill", "remove",
    "unlink", "rmdir", "rename", "replace", "environ", "getenv", "putenv", "modules", "open",
    "read_text", "write_text", "read_bytes", "write_bytes", "f_globals", "f_locals", "f_back",
    "gi_frame", "tb_frame", "cr_frame", "func_globals", "get_handle", "pickle", "loads", "dumps",
    "urlopen", "urllib", "Popen", "system_info",
}


class UnsafeCode(Exception):
    """Código recusado pela validação."""


def validate_code(code: str) -> ast.Module:
    """Faz o parse e recusa construções perigosas. Levanta SyntaxError ou UnsafeCode."""
    tree = ast.parse(code)
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            raise UnsafeCode("imports não são permitidos; `pd`, `np`, `plt` e `df` já estão disponíveis")
        if isinstance(node, ast.Name):
            if node.id in BLOCKED_NAMES or node.id.startswith("__"):
                raise UnsafeCode(f"o nome `{node.id}` não é permitido")
        if isinstance(node, ast.ClassDef):
            raise UnsafeCode("definir classes não é permitido; use funções, dicionários ou colunas do DataFrame")
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            v = node.value
            if _DUNDER_STRING.search(v) or ("{" in v and "__" in v):
                raise UnsafeCode("strings com nomes dunder (`__x__`) ou `{}` com `__` não são permitidas (evita str.format/query maliciosos)")
        if isinstance(node, ast.Attribute):
            attr = node.attr
            if attr.startswith("_") or attr in BLOCKED_ATTRS or attr.startswith("read_"):
                raise UnsafeCode(f"o atributo `{attr}` não é permitido")
    return tree


BLOCKED_EVENT_PREFIXES = (
    "os.system", "os.exec", "os.posix_spawn", "os.spawn", "os.fork", "os.forkpty", "os.kill",
    "os.killpg", "os.putenv", "os.unsetenv", "subprocess.", "socket.", "ctypes.", "pty.",
    "webbrowser.", "ftplib.", "smtplib.", "telnetlib.", "urllib.Request", "http.client.",
    "shutil.", "mmap.", "sqlite3.", "resource.setrlimit", "signal.", "pickle.find_class",
    "multiprocessing.", "winreg.", "msvcrt.", "syslog.",
)
_WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC
PATH_EVENTS = {
    "os.mkdir", "os.rename", "os.remove", "os.rmdir", "os.chmod", "os.chown", "os.truncate",
    "os.symlink", "os.link", "os.utime", "os.listdir", "os.scandir", "os.chdir", "os.walk",
}


class SandboxViolation(RuntimeError):
    """Levantada pelo hook de auditoria quando o código tenta algo proibido."""


def _real(path) -> str | None:
    try:
        if isinstance(path, int):
            return None
        return os.path.realpath(os.fsdecode(path))
    except (TypeError, ValueError):
        return None


def install_audit_hook(out_dir: str, read_roots: list[str]) -> None:
    """Instala a barreira estrutural. Depois de instalado, o hook não pode ser removido."""
    out = os.path.realpath(out_dir)
    readable = tuple(os.path.realpath(p) for p in read_roots) + (out,)
    ro_exact = {"/etc/localtime", "/etc/ld.so.cache", "/etc/mime.types", "/proc/self/maps"}
    ro_prefix = ("/dev/", "/proc/self/", "/proc/cpuinfo", "/proc/meminfo", "/sys/devices/system/cpu",
                 "/sys/fs/cgroup", "/usr/share/zoneinfo", "/usr/share/fonts", "/usr/local/share/fonts", "/usr/lib", "/lib")

    def inside(path: str, roots) -> bool:
        return any(path == r or path.startswith(r.rstrip("/") + "/") for r in roots)

    def can_read(path: str) -> bool:
        return inside(path, readable) or path in ro_exact or path.startswith(ro_prefix)

    def hook(event: str, args) -> None:
        if event.startswith(BLOCKED_EVENT_PREFIXES):
            raise SandboxViolation(f"evento bloqueado: {event}")
        if event == "open":
            path = _real(args[0]) if args else None
            if path is None:
                return
            flags = args[2] if len(args) > 2 and isinstance(args[2], int) else 0
            mode = args[1] if len(args) > 1 and isinstance(args[1], str) else "r"
            writing = bool(flags & _WRITE_FLAGS) or any(c in mode for c in "wax+")
            if writing:
                if not (inside(path, [out]) or path == "/dev/null"):
                    raise SandboxViolation(f"escrita fora da pasta de saída: {path}")
            elif not can_read(path):
                raise SandboxViolation(f"leitura fora das áreas permitidas: {path}")
        elif event in PATH_EVENTS:
            for a in args[:2]:
                path = _real(a)
                if path is None or not isinstance(a, (str, bytes, os.PathLike)):
                    continue
                allowed = inside(path, [out]) if event not in ("os.listdir", "os.scandir", "os.walk", "os.chdir") else can_read(path)
                if not allowed:
                    raise SandboxViolation(f"{event} fora das áreas permitidas: {path}")

    sys.addaudithook(hook)


def apply_resource_limits(cpu_seconds: int = 30, memory_mb: int = 3072, file_mb: int = 50) -> None:
    """Limites do sistema operacional. Em plataformas sem `resource` (Windows), não faz nada."""
    try:
        import resource
    except ImportError:
        return
    for name, value in (
        ("RLIMIT_CPU", cpu_seconds),
        ("RLIMIT_AS", memory_mb * 1024 * 1024),
        ("RLIMIT_FSIZE", file_mb * 1024 * 1024),
        ("RLIMIT_NOFILE", 256),
        ("RLIMIT_CORE", 0),
    ):
        limit = getattr(resource, name, None)
        if limit is None:
            continue
        try:
            resource.setrlimit(limit, (value, value))
        except (ValueError, OSError):
            pass


def column_hint(missing, columns: list[str]) -> str:
    """Mensagem de ajuda para KeyError: sugere colunas parecidas e lista as disponíveis."""
    close = difflib.get_close_matches(str(missing), columns, n=3, cutoff=0.5)
    hint = f"coluna ou chave {missing!r} não existe."
    if close:
        hint += f" Você quis dizer: {', '.join(close)}?"
    return hint + f" Colunas disponíveis: {', '.join(columns)}"


def _format(value) -> str:
    if hasattr(value, "to_string"):
        return value.to_string()
    return str(value)


def _truncate(text: str) -> str:
    if len(text) <= MAX_OUTPUT:
        return text
    return text[:MAX_OUTPUT] + f"\n... [saída truncada em {MAX_OUTPUT} caracteres]"


_PLOT_ATTRS = {"plot", "hist", "boxplot", "scatter", "bar", "barh", "pie", "area", "kde", "density", "hexbin", "line", "figure"}


def _uses_plotting(tree: ast.AST) -> bool:
    """True se o código parece gerar gráficos (usa `plt` ou métodos de plotagem do pandas)."""
    for n in ast.walk(tree):
        if isinstance(n, ast.Name) and n.id == "plt":
            return True
        if isinstance(n, ast.Attribute) and n.attr in _PLOT_ATTRS:
            return True
        if isinstance(n, ast.Constant) and n.value in _PLOT_ATTRS:  # kind="bar", .plot(kind=...)
            return True
    return False


def run(payload: dict) -> dict:
    apply_resource_limits()
    os.environ["MPLBACKEND"] = "Agg"  # vale também se o pandas importar o matplotlib por conta própria (df.plot)
    import numpy as np
    import pandas as pd

    code = payload["code"]
    # `skip_validation` existe só para a suíte de red team provar que a barreira estrutural
    # segura o que a validação por AST deixaria passar. O sandbox.py nunca o envia em produção.
    tree = ast.parse(code) if payload.get("skip_validation") else validate_code(code)

    # matplotlib custa ~0,3 s de importação: só entra antes se o código usa `plt` (df.plot importa por conta própria)
    sys.dont_write_bytecode = True  # imports tardios não podem tentar gravar .pyc (o hook bloqueia escritas)
    plt: Any = None
    if _uses_plotting(tree):
        import matplotlib.backends.backend_agg  # noqa: F401  (backend carregado antes do hook)
        import matplotlib.pyplot as plt
        import pandas.plotting._matplotlib  # noqa: F401

    df = pd.read_csv(payload["csv_path"], parse_dates=payload.get("date_columns", []))
    import sysconfig

    read_roots = [payload["csv_path"], sys.prefix, sys.base_prefix, sysconfig.get_paths()["stdlib"],
                  sysconfig.get_paths()["purelib"], sysconfig.get_paths()["platlib"], "/usr/local/lib", "/usr/lib"]
    install_audit_hook(payload["out_dir"], read_roots)
    safe_builtins = {name: getattr(_builtins, name) for name in ALLOWED_BUILTINS}
    env = {"__builtins__": safe_builtins, "pd": pd, "np": np, "plt": plt, "df": df}

    last_expr = None
    if tree.body and isinstance(tree.body[-1], ast.Expr):
        last_stmt = tree.body.pop()
        assert isinstance(last_stmt, ast.Expr)
        last_expr = ast.Expression(last_stmt.value)

    stdout = io.StringIO()
    try:
        with contextlib.redirect_stdout(stdout):
            exec(compile(tree, "<agente>", "exec"), env)
            if last_expr is not None:
                value = eval(compile(last_expr, "<agente>", "eval"), env)
                # Não exibe objetos do matplotlib (ex.: Text(0.5, 0, 'x')), que são só ruído.
                if value is not None and not type(value).__module__.startswith("matplotlib"):
                    print(_format(value))
    except KeyError as exc:
        raise KeyError(column_hint(exc.args[0] if exc.args else "", list(df.columns))) from None

    figure_path = None
    plt = plt or sys.modules.get("matplotlib.pyplot")
    if plt is not None and plt.get_fignums():
        out_dir = Path(payload["out_dir"])
        out_dir.mkdir(parents=True, exist_ok=True)
        figure_path = str(out_dir / f"grafico_{uuid.uuid4().hex[:8]}.png")
        plt.gcf().savefig(figure_path, dpi=120, bbox_inches="tight")
        plt.close("all")

    return {"output": _truncate(stdout.getvalue()), "figure": figure_path, "error": None}


def main() -> int:
    payload = json.loads(sys.stdin.read())
    try:
        result = run(payload)
    except UnsafeCode as exc:
        result = {"output": "", "figure": None, "error": f"Código recusado: {exc}"}
    except SyntaxError as exc:
        result = {"output": "", "figure": None, "error": f"SyntaxError: {exc.msg} (linha {exc.lineno})"}
    except SandboxViolation as exc:
        result = {"output": "", "figure": None, "error": f"Bloqueado pelo sandbox: {exc}", "violation": True}
    except Exception as exc:  # erro do código do agente: devolvido para ele corrigir
        violation = isinstance(exc.__cause__, SandboxViolation) or "evento bloqueado" in str(exc)
        result = {"output": "", "figure": None, "error": f"{type(exc).__name__}: {exc}", "violation": violation}
    (sys.__stdout__ or sys.stdout).write(f"\n{MARKER}{json.dumps(result, ensure_ascii=False)}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
