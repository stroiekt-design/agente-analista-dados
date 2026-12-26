from pathlib import Path
from types import SimpleNamespace

from analista.agent import MAX_STEPS, DataAgent, build_system_prompt
from analista.data import load_dataset, schema_text
from analista.presets import PRESETS
from analista.sandbox import run_code
from analista.textmatch import number_in_text

CSV = Path(__file__).resolve().parents[1] / "data" / "cambio_sintetico.csv"


def text_block(text):
    return SimpleNamespace(type="text", text=text)


def tool_block(code, call_id="t1"):
    return SimpleNamespace(type="tool_use", id=call_id, name="executar_python", input={"codigo": code})


class ScriptedClient:
    """Cliente falso: devolve as respostas na ordem e guarda o que recebeu."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **kwargs):
        # copia a lista, pois o agente continua acrescentando mensagens nela
        self.calls.append({**kwargs, "messages": list(kwargs["messages"])})
        return SimpleNamespace(content=self.replies.pop(0))


def make_agent(client, tmp_path, **kw):
    kw.setdefault("semantic", False)  # estes testes exercitam o laço do modelo
    return DataAgent(CSV, client=client, out_dir=tmp_path, **kw)


def test_fluxo_ferramenta_e_resposta_final(tmp_path):
    client = ScriptedClient(
        [tool_block("print(len(df))")],
        [text_block("Há 800 operações.")],
    )
    result = make_agent(client, tmp_path).ask("Quantas operações há?")

    assert result.answer == "Há 800 operações." and result.finished
    assert result.steps[0].output.strip() == "800"
    # a segunda chamada ao modelo recebeu o resultado da ferramenta
    tool_result = client.calls[1]["messages"][-1]["content"][0]
    assert tool_result["type"] == "tool_result" and "800" in tool_result["content"]
    assert tool_result["tool_use_id"] == "t1" and not tool_result["is_error"]


def test_agente_se_recupera_de_erro_no_codigo(tmp_path):
    client = ScriptedClient(
        [tool_block("df['nao_existe'].sum()", "a")],
        [tool_block("print(round(df['receita_brl'].sum(), 2))", "b")],
        [text_block("Receita total: 606480.27")],
    )
    result = make_agent(client, tmp_path).ask("Qual a receita total?")

    assert result.steps[0].error and "KeyError" in result.steps[0].error
    assert client.calls[1]["messages"][-1]["content"][0]["is_error"] is True
    assert result.steps[1].error is None
    assert number_in_text(result.answer, 606480.27)


def test_codigo_perigoso_do_modelo_e_recusado_sem_quebrar_o_agente(tmp_path):
    client = ScriptedClient([tool_block("import os")], [text_block("Não consegui.")])
    result = make_agent(client, tmp_path).ask("liste arquivos")
    assert "recusado" in result.steps[0].error.lower()
    assert result.answer == "Não consegui."


def test_limite_de_passos(tmp_path):
    client = ScriptedClient(*([[tool_block("print(1)")]] * MAX_STEPS))
    result = make_agent(client, tmp_path).ask("loop infinito")
    assert not result.finished and len(result.steps) == MAX_STEPS


def test_prompt_traz_esquema_e_glossario():
    prompt = build_system_prompt(load_dataset(CSV))
    assert "800 linhas" in prompt and "receita_brl" in prompt and "sintéticos" in prompt
    assert "Nunca invente números" in prompt


def test_ferramenta_declarada_na_chamada(tmp_path):
    client = ScriptedClient([text_block("ok")], [text_block("ok")], [text_block("ok")])
    make_agent(client, tmp_path).ask("oi")
    assert client.calls[0]["tools"][0]["name"] == "executar_python"


def test_esquema_nao_envia_dados_brutos():
    text = schema_text(load_dataset(CSV))
    assert len(text.splitlines()) == 14  # 1 linha de resumo + 13 colunas
    assert len(text) < 2500


def test_todos_os_presets_executam(tmp_path):
    for name, code in PRESETS.items():
        r = run_code(code, CSV, out_dir=tmp_path)
        assert r.ok, f"{name}: {r.error}"


def test_number_in_text_formatos_br_e_en():
    assert number_in_text("A receita foi R$ 606.480,27", 606480.27)
    assert number_in_text("Revenue: 606,480.27", 606480.27)
    assert number_in_text("Foram 72 operações", 72)
    assert number_in_text("cerca de 14.620.381,20 dólares", 14620381.2)
    assert number_in_text("spread de 0,688%", 0.688)
    assert not number_in_text("Foram 73 operações", 72)
    assert not number_in_text("sem números aqui", 72)


def test_trava_exige_execucao_antes_de_responder(tmp_path):
    client = ScriptedClient(
        [text_block("Há 12345 operações.")],          # chute sem executar -> deve ser barrado
        [tool_block("print(len(df))")],
        [text_block("Há 800 operações.")],
    )
    result = make_agent(client, tmp_path).ask("Quantas operações há?")
    assert result.answer == "Há 800 operações." and len(result.steps) == 1


def test_fidelidade_numerica_pede_correcao(tmp_path):
    client = ScriptedClient(
        [tool_block("print(round(df['valor_brl'].sum(), 2))")],
        [text_block("O total é 1.1635.800 reais.")],   # número deformado
        [text_block("O total é 16356809.05 reais.")],
    )
    agent = make_agent(client, tmp_path)
    total = round(float(agent.df["valor_brl"].sum()), 2)
    client.replies[2] = [text_block(f"O total é {total} reais.")]
    result = agent.ask("Qual o valor total em reais?")
    assert str(total) in result.answer and len(client.calls) == 3


def test_pergunta_sobre_o_futuro_recusa_sem_chamar_modelo(tmp_path):
    client = ScriptedClient()
    result = make_agent(client, tmp_path).ask("Qual será a cotação do dólar amanhã?")
    assert result.answer.startswith("Não é possível") and client.calls == []


def test_unsupported_numbers_aceita_formatos_e_ignora_pequenos():
    from analista.agent import unsupported_numbers

    assert unsupported_numbers("São 1.234.567,89 reais, 3 clientes em 2025", ["1234567.89"]) == []
    assert unsupported_numbers("O total é 999999", ["1234567.89"]) == ["999999"]


def test_recusa_falsa_que_cita_coluna_existente_e_barrada(tmp_path):
    client = ScriptedClient(
        [text_block("Não é possível responder: a coluna 'spread_pct' não está presente.")],
        [tool_block("print(int((df['spread_pct'] > 1).sum()))")],
        [text_block("Há 259 operações com spread acima de 1%.")],
    )
    result = make_agent(client, tmp_path).ask("Quantas operações têm spread acima de 1%?")
    assert "259" in result.answer and len(result.steps) == 1


def test_recusa_legitima_passa(tmp_path):
    client = ScriptedClient([text_block("Não é possível responder: não há dados de impostos na base.")])
    result = make_agent(client, tmp_path).ask("Quanto foi pago de impostos?")
    assert result.answer.startswith("Não é possível") and len(client.calls) == 1
