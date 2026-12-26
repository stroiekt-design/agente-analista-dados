"""API HTTP (FastAPI). Rodar: `uvicorn analista.api:app`. CSV via variável AGENT_CSV (padrão: dataset sintético)."""

from __future__ import annotations

import base64
import os
import shutil
from functools import lru_cache
from pathlib import Path

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from .data import DEFAULT_CSV, DatasetError, load_dataset
from .ops import install as install_ops  # noqa: E402
from .presets import PRESETS
from .sandbox import run_code

app = FastAPI(title="Agente Analista de Dados", version="0.3.0")
install_ops(app)


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)


class StepOut(BaseModel):
    code: str
    output: str
    error: str | None = None


class AskResponse(BaseModel):
    answer: str
    steps: list[StepOut]
    input_tokens: int
    output_tokens: int
    seconds: float
    finished: bool
    via: str = "llm"


class PresetResponse(BaseModel):
    ok: bool
    output: str
    error: str | None = None
    figure_png_base64: str | None = None


def csv_path() -> Path:
    return Path(os.getenv("AGENT_CSV", str(DEFAULT_CSV)))


@lru_cache(maxsize=1)
def agent():
    from .agent import DataAgent

    return DataAgent(csv_path())


@app.get("/health")
def health() -> dict:
    try:
        df = load_dataset(csv_path())
    except DatasetError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return {"status": "ok", "rows": len(df), "columns": list(df.columns), "llm_configured": bool(os.getenv("ANTHROPIC_API_KEY"))}


@app.get("/presets")
def presets() -> list[str]:
    return list(PRESETS)


@app.post("/presets/{name}", response_model=PresetResponse)
def run_preset(name: str) -> PresetResponse:
    if name not in PRESETS:
        raise HTTPException(status_code=404, detail=f"preset desconhecido: {name!r}")
    result = run_code(PRESETS[name], csv_path())
    figure = None
    if result.figure and Path(result.figure).is_file():
        figure = base64.b64encode(Path(result.figure).read_bytes()).decode()
    if result.figure:
        shutil.rmtree(Path(result.figure).parent, ignore_errors=True)  # não acumula diretórios temporários
    return PresetResponse(ok=result.ok, output=result.output, error=result.error, figure_png_base64=figure)


@app.post("/ask", response_model=AskResponse)
def ask(req: AskRequest) -> AskResponse:
    r = agent().ask(req.question)  # sem ANTHROPIC_API_KEY responde só o que a camada semântica resolve
    for fig in r.figures:
        shutil.rmtree(Path(fig).parent, ignore_errors=True)
    return AskResponse(
        answer=r.answer, steps=[StepOut(code=s.code, output=s.output, error=s.error) for s in r.steps],
        input_tokens=r.input_tokens, output_tokens=r.output_tokens, seconds=round(r.seconds, 2), finished=r.finished, via=r.via,
    )
