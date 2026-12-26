"""O cliente Gemini traduz o ciclo de tool use sem chamar a rede (a API é simulada)."""

import pytest

from analista.gemini_llm import GeminiToolClient, _to_contents


def _client(monkeypatch, replies):
    monkeypatch.setenv("GEMINI_API_KEY", "chave-de-teste")
    c = GeminiToolClient(min_interval=0)
    seen = []

    def fake_post(model, body):
        seen.append(body)
        return replies.pop(0)

    c.messages._post = fake_post  # type: ignore[method-assign]
    return c, seen


def test_exige_chave(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(RuntimeError):
        GeminiToolClient()


def test_function_call_vira_tool_use_e_resposta_volta_como_function_response(monkeypatch):
    call = {"functionCall": {"name": "executar_python", "args": {"codigo": "print(1)"}}, "thoughtSignature": "sig"}
    replies = [
        {"candidates": [{"content": {"parts": [call]}}], "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 3}},
        {"candidates": [{"content": {"parts": [{"text": "Resultado: 1"}]}}]},
    ]
    c, seen = _client(monkeypatch, replies)
    tool = {"name": "executar_python", "description": "d", "input_schema": {"type": "object", "properties": {}}}
    r1 = c.messages.create(system="s", tools=[tool], messages=[{"role": "user", "content": "q"}])
    assert r1.content[0].type == "tool_use" and r1.content[0].input == {"codigo": "print(1)"}
    assert (r1.usage.input_tokens, r1.usage.output_tokens) == (10, 3)
    msgs = [
        {"role": "user", "content": "q"},
        {"role": "assistant", "content": r1.content},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "g_1", "content": "1"}]},
    ]
    r2 = c.messages.create(system="s", tools=[tool], messages=msgs)
    assert r2.content[0].text == "Resultado: 1"
    contents = seen[1]["contents"]
    assert contents[1]["parts"][0]["thoughtSignature"] == "sig"  # a assinatura de raciocínio é devolvida
    assert contents[2]["parts"][0]["functionResponse"]["response"] == {"result": "1"}


def test_conversao_de_texto_simples():
    assert _to_contents([{"role": "user", "content": "oi"}]) == [{"role": "user", "parts": [{"text": "oi"}]}]
