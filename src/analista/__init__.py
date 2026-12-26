"""Agente analista de dados com execução isolada de código pandas."""

from .agent import AgentResult, DataAgent, Step
from .sandbox import ExecResult, run_code

__all__ = ["AgentResult", "DataAgent", "ExecResult", "Step", "run_code"]
__version__ = "0.1.0"
