"""Executa o código do agente em um subprocesso isolado, com tempo limite."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from .runner import MARKER

RUNNER = Path(__file__).with_name("runner.py")


@dataclass(frozen=True)
class ExecResult:
    ok: bool
    output: str
    error: str | None = None
    figure: str | None = None
    violation: bool = False
    seconds: float = 0.0

from .log import get_logger  # noqa: E402

log = get_logger()

_NETNS: bool | None = None


def network_isolation_available() -> bool:
    """True se `unshare -rn` (namespace de rede vazio, sem root) funciona nesta máquina."""
    global _NETNS
    if _NETNS is None:
        exe = shutil.which("unshare")
        try:
            _NETNS = exe is not None and subprocess.run([exe, "-rn", "true"], capture_output=True, timeout=5).returncode == 0
        except (OSError, subprocess.SubprocessError):
            _NETNS = False
    return _NETNS


def _cleaned_csv(csv_path: str | Path, out: Path) -> Path:
    """O código do agente enxerga o mesmo `df` limpo do prompt: grava (uma vez por arquivo e mtime) o CSV já limpo."""
    from .data import DatasetError, load_dataset

    src = Path(csv_path).resolve()
    key = hashlib.sha1(f"{src}:{src.stat().st_mtime_ns}".encode()).hexdigest()[:12]
    target = out / f"limpo_{key}.csv"
    if not target.exists():
        try:
            load_dataset(src).to_csv(target, index=False)
        except DatasetError:
            return src  # arquivo inválido: o runner reporta o erro de leitura como antes
    return target


def _run_code(
    code: str,
    csv_path: str | Path,
    out_dir: str | Path | None = None,
    timeout: float = 20.0,
    date_columns: tuple[str, ...] = ("data",),
    isolate_network: bool | None = None,
    _skip_validation_for_testing: bool = False,
) -> ExecResult:
    """Roda `code` com `df` carregado de `csv_path`. Nunca levanta por erro do código."""
    out = Path(out_dir) if out_dir else Path(tempfile.mkdtemp(prefix="analista_"))
    out.mkdir(parents=True, exist_ok=True)
    csv_path = _cleaned_csv(csv_path, out)
    with Path(csv_path).open(encoding="utf-8", errors="replace") as fh:
        header = fh.readline().strip().split(",")
    date_columns = tuple(c for c in date_columns if c in header)
    payload = {
        "code": code,
        "csv_path": str(Path(csv_path).resolve()),
        "out_dir": str(out),
        "date_columns": list(date_columns),
        "skip_validation": _skip_validation_for_testing,
    }
    # Ambiente mínimo: o processo filho não enxerga ANTHROPIC_API_KEY nem outras variáveis.
    env = {"PATH": os.environ.get("PATH", ""), "MPLBACKEND": "Agg", "MPLCONFIGDIR": str(out / ".mpl"), "HOME": str(out), "TMPDIR": str(out)}
    if isolate_network is None:
        isolate_network = network_isolation_available()
    cmd = [sys.executable, "-I", str(RUNNER)]
    if isolate_network:
        cmd = [shutil.which("unshare") or "unshare", "-rn", *cmd]
    started = time.perf_counter()
    try:
        proc = subprocess.run(
            cmd,
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=out,
            env=env,
        )
    except subprocess.TimeoutExpired:
        return ExecResult(False, "", f"Tempo limite excedido ({timeout:g}s). Simplifique a análise.")

    line = next((l for l in reversed(proc.stdout.splitlines()) if l.startswith(MARKER)), None)
    if line is None:
        detail = (proc.stderr or proc.stdout).strip().splitlines()[-1:] or ["sem detalhes"]
        return ExecResult(False, "", f"Falha ao executar o código: {detail[0]}")
    data = json.loads(line[len(MARKER):])
    return ExecResult(
        ok=data["error"] is None, output=data["output"], error=data["error"], figure=data["figure"],
        violation=bool(data.get("violation")), seconds=time.perf_counter() - started,
    )


def run_code(*args, **kwargs) -> ExecResult:
    """Executa o código no sandbox e registra um evento estruturado (sem o conteúdo do código)."""
    result = _run_code(*args, **kwargs)
    log.info("sandbox_run", extra={"ok": result.ok, "violation": result.violation, "seconds": round(result.seconds, 3),
                                    "has_figure": bool(result.figure), "error_type": (result.error or "").split(":")[0][:60] or None})
    return result
