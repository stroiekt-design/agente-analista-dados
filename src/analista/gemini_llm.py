"""Backend Gemini (Google AI Studio, plano gratuito) com a interface mínima do cliente Anthropic.

Usa *function calling* nativo da API REST (só biblioteca padrão). A chave vem de GEMINI_API_KEY e nunca é gravada.
Resultados com este backend são do Gemini, não do Claude.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field

DEFAULT_MODEL = "gemini-3.1-flash-lite"
_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


@dataclass
class _Text:
    text: str
    type: str = "text"
    raw: dict | None = None


@dataclass
class _ToolUse:
    id: str
    input: dict
    name: str = "executar_python"
    type: str = "tool_use"
    raw: dict | None = None


@dataclass
class _Usage:
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass
class _Resp:
    content: list
    usage: object = field(default_factory=_Usage)


def _to_contents(messages: list[dict]) -> list[dict]:
    out: list[dict] = []
    for m in messages:
        c = m["content"]
        if isinstance(c, str):
            out.append({"role": "user" if m["role"] == "user" else "model", "parts": [{"text": c}]})
        elif m["role"] == "assistant":
            parts = [b.raw for b in c if getattr(b, "raw", None)]
            out.append({"role": "model", "parts": parts or [{"text": ""}]})
        else:
            parts = [
                {"functionResponse": {"name": "executar_python", "response": {"result": str(r.get("content", ""))}}}
                for r in c
            ]
            out.append({"role": "user", "parts": parts})
    return out


class _Messages:
    def __init__(self, owner: GeminiToolClient):
        self._o = owner
        self._n = 0

    def _post(self, model: str, body: dict) -> dict:
        req = urllib.request.Request(
            _URL.format(model=model), data=json.dumps(body).encode(), method="POST",
            headers={"Content-Type": "application/json", "x-goog-api-key": self._o.key},
        )
        last = ""
        for attempt in range(8):
            wait = self._o.min_interval - (time.monotonic() - self._o.last)
            if wait > 0:
                time.sleep(wait)
            self._o.last = time.monotonic()
            try:
                with urllib.request.urlopen(req, timeout=90) as r:
                    return json.loads(r.read())
            except urllib.error.HTTPError as e:
                last = f"HTTP {e.code}: {e.read()[:200].decode('utf-8', 'replace')}"
                if e.code in (429, 500, 503):
                    time.sleep(min(60, 5 * 2**attempt))
                    continue
                raise RuntimeError(last) from None
            except (urllib.error.URLError, TimeoutError) as e:
                last = str(e)
                time.sleep(5)
        raise RuntimeError(f"Gemini indisponível após tentativas: {last}")

    def create(self, model=None, max_tokens=2000, system="", tools=None, messages=None, **_):
        body: dict = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": _to_contents(messages or []),
            "generationConfig": {"temperature": 0, "maxOutputTokens": max_tokens},
        }
        if tools:
            body["tools"] = [{"functionDeclarations": [
                {"name": t["name"], "description": t["description"], "parameters": t["input_schema"]} for t in tools
            ]}]
        data = self._post(model or self._o.model, body)
        cand = (data.get("candidates") or [{}])[0]
        blocks: list = []
        for part in (cand.get("content") or {}).get("parts", []):
            if "functionCall" in part:
                self._n += 1
                blocks.append(_ToolUse(f"g_{self._n}", dict(part["functionCall"].get("args") or {}), raw=part))
            elif part.get("text") and not part.get("thought"):
                blocks.append(_Text(part["text"], raw=part))
        if not blocks:
            blocks = [_Text("", raw={"text": ""})]
        u = data.get("usageMetadata", {})
        return _Resp(blocks, _Usage(u.get("promptTokenCount", 0), u.get("candidatesTokenCount", 0)))


class GeminiToolClient:
    def __init__(self, model: str = DEFAULT_MODEL, min_interval: float = 4.0):
        self.key = os.environ.get("GEMINI_API_KEY", "")
        if not self.key:
            raise RuntimeError("Defina GEMINI_API_KEY (chave do Google AI Studio).")
        self.model = model
        self.min_interval = min_interval  # segundos entre chamadas (respeita o limite gratuito)
        self.last = 0.0
        self.messages = _Messages(self)
