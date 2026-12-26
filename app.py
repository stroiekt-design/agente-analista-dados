"""Interface web: `streamlit run app.py`."""

import os
import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).parent / "src"))

from analista.data import DEFAULT_CSV, load_dataset  # noqa: E402
from analista.presets import PRESETS  # noqa: E402
from analista.sandbox import run_code  # noqa: E402

st.set_page_config(page_title="Analista de Dados de Câmbio", page_icon="📊", layout="wide")
st.title("📊 Analista de Dados de Câmbio")
st.caption("Pergunte em português: o agente escreve código pandas, executa em um processo isolado e responde com os números.")

df = load_dataset(DEFAULT_CSV)
has_key = bool(os.getenv("ANTHROPIC_API_KEY"))


def show_steps(steps):
    for i, step in enumerate(steps, start=1):
        with st.expander(f"Passo {i}: código executado", expanded=False):
            st.code(step.code, language="python")
            if step.error:
                st.error(step.error)
            elif step.output:
                st.text(step.output)
        if step.figure:
            st.image(step.figure)


with st.sidebar:
    st.write("**Dados:** operações de câmbio **sintéticas** (800 linhas).")
    st.dataframe(df.head(8))
    st.write(f"**Modo:** {'Agente (Claude)' if has_key else 'Análises prontas'}")
    if not has_key:
        st.info("Defina `ANTHROPIC_API_KEY` para fazer perguntas livres ao agente.")

tab_agent, tab_presets = st.tabs(["Pergunte ao agente", "Análises prontas"])

with tab_agent:
    question = st.text_input("Sua pergunta", placeholder="Ex.: Qual canal gerou a maior receita?", disabled=not has_key)
    if question and has_key:
        from analista.agent import DataAgent

        with st.spinner("Analisando..."):
            result = DataAgent(DEFAULT_CSV).ask(question)
        st.markdown(result.answer)
        show_steps(result.steps)

with tab_presets:
    name = st.selectbox("Escolha uma análise", list(PRESETS))
    if st.button("Executar"):
        code = PRESETS[name]
        st.code(code, language="python")
        result = run_code(code, DEFAULT_CSV)
        if result.ok:
            st.text(result.output)
            if result.figure:
                st.image(result.figure)
        else:
            st.error(result.error)
