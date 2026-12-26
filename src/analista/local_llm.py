"""Backend de LLM local (open-weight, CPU, sem chave) com a interface mínima do cliente Anthropic.

Traduz o ciclo de tool use do agente para um modelo pequeno que não tem tool use nativo: o modelo escreve um
bloco ```python```; o adaptador o converte em `tool_use` (`executar_python`) e, quando a execução devolve a saída,
pede a resposta final em texto. Resultados com este backend NÃO representam um LLM de fronteira.
Requer `pip install transformers torch`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

DEFAULT_MODEL = "Qwen/Qwen2.5-Coder-1.5B-Instruct"
_CODE = re.compile(r"```(?:python)?\s*\n(.*?)```", re.S)
_EXTRA = (
    "\n\nINSTRUÇÕES DE FORMATO: para consultar os dados, responda com UM bloco ```python``` que usa o DataFrame `df` "
    "já carregado e imprime o resultado com print(). Quando receber a saída da execução, responda a pergunta em UMA "
    "frase curta, em português, sem código. Se a saída for um ERRO, envie um novo bloco ```python``` corrigido."
)


@dataclass
class _Text:
    text: str
    type: str = "text"


@dataclass
class _ToolUse:
    id: str
    input: dict
    name: str = "executar_python"
    type: str = "tool_use"


@dataclass
class _Resp:
    content: list
    usage: object = field(default=None)


def _flatten(messages: list[dict]) -> list[dict]:
    out: list[dict] = []
    for m in messages:
        c = m["content"]
        if isinstance(c, str):
            out.append({"role": m["role"], "content": c})
        elif m["role"] == "assistant":
            parts = []
            for b in c:
                if getattr(b, "type", "") == "tool_use":
                    parts.append("```python\n" + b.input.get("codigo", "") + "\n```")
                elif getattr(b, "type", "") == "text":
                    parts.append(b.text)
            out.append({"role": "assistant", "content": "\n".join(parts)})
        else:
            body = "\n".join(str(r.get("content", "")) for r in c)
            out.append({"role": "user", "content": f"Saída da execução:\n{body}\n\nAgora responda em uma frase ou corrija o erro."})
    return out


class _Messages:
    def __init__(self, owner: LocalToolClient):
        self._o = owner
        self._n = 0

    def create(self, model=None, max_tokens=400, system="", tools=None, messages=None, **_):
        import torch

        o = self._o
        chat = [{"role": "system", "content": system + _EXTRA}] + _flatten(messages or [])
        ids = o.tok(o.tok.apply_chat_template(chat, tokenize=False, add_generation_prompt=True), return_tensors="pt")
        with torch.no_grad():
            out = o.model.generate(**ids, max_new_tokens=min(max_tokens, 350), do_sample=False)
        text = str(o.tok.decode(out[0][ids["input_ids"].shape[1]:], skip_special_tokens=True))
        m = _CODE.search(text)
        if m:
            self._n += 1
            return _Resp([_ToolUse(f"local_{self._n}", {"codigo": m.group(1).strip()})])
        return _Resp([_Text(text.strip())])


class LocalToolClient:
    def __init__(self, model_name: str = DEFAULT_MODEL):
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer

        torch.set_num_threads(2)
        self.tok = AutoTokenizer.from_pretrained(model_name)
        self.model = AutoModelForCausalLM.from_pretrained(model_name, dtype=torch.bfloat16).eval()
        self.messages = _Messages(self)
