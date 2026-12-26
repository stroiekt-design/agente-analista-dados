# 📊 Agente Analista de Dados — câmbio

## ⚡ Em 30 segundos

- **Problema:** deixar uma IA escrever e executar código para analisar dados é arriscado. Aqui o código roda em um **sandbox em camadas** e o agente só responde com números calculados, nunca estimados.
- **Resultado de segurança:** o red team (25 técnicas de ataque) teve **0 vitórias do atacante**.
- **Resultado de acurácia, sem chave de API:** a camada semântica determinística acertou **30 de 31** perguntas (97%, IC 95% 84–99%) em um conjunto escrito antes dela e rodado uma única vez. Medindo só o LLM local (Qwen2.5-Coder 1,5 B, camada semântica desligada) nas 28 perguntas de desenvolvimento: **18 de 28 (64%, IC 95% 46–79%)**.
- **Com um modelo de nível médio (Gemini 3.1 Flash Lite, plano gratuito), só o modelo, sem a camada determinística:** **27/28** (96%, IC 95% 82–99%) no conjunto de desenvolvimento, **27/28** na base suja (mesma pergunta ambígua) e **31/31** (100%, IC 95% 89–100%) no holdout 2, rodado uma única vez. Não é o Claude.
- **Dados sujos:** uma camada de limpeza determinística (datas em dois formatos, decimal com vírgula, milhar com ponto, caixa e acentos nas categorias, duplicatas) devolve a base estragada de propósito idêntica à original (testado coluna a coluna). Com ela, o agente acerta o mesmo número de perguntas na base suja e na limpa (LLM local 18/28 nas duas; camada semântica 30/31 e 20/20).
- **Limite:** a acurácia com o Claude **não foi medida** (exige chave de API), o LLM local de 1,5 B é fraco e o Gemini medido é um modelo pequeno e rápido. As regras semânticas foram escritas por quem escreveu as perguntas, então com perguntas de outra pessoa a taxa será menor. Os dados são sintéticos, a sujeira foi inventada por mim (a real terá formas que não previ) e o sandbox reduz o risco, não o elimina.
- **Rodar sem chave de API:** `python data/generate_data.py && python -m analista.cli --preset "Receita por canal"` (após `pip install -e ".[app,dev]"`).
- **O que o projeto demonstra:** laço de *tool use*, execução segura de código, red team automatizado, observabilidade, avaliação com holdout, CI e Docker endurecido.

Agente de IA que responde perguntas em português sobre uma base de operações de câmbio. O **Claude escreve código pandas**, o código roda em um **processo isolado** com validação de segurança e tempo limite, e o agente responde com os números calculados, nunca estimados.

Projeto de portfólio que demonstra um agente com *tool use* de ponta a ponta: laço de decisão, execução segura de código, recuperação de erros, **avaliação contra respostas de referência** e testes automatizados.

## Como funciona

```mermaid
flowchart LR
    P[Pergunta] --> C[Claude]
    C -- "tool use: executar_python" --> E[Executor isolado]
    E -- "resultado ou erro (o modelo corrige e tenta de novo)" --> C
    C --> R[Resposta final em português com os números e gráfico, se pedido]
```

- **Agente** (`agent.py`): laço de *tool use* com até 6 passos. O prompt de sistema traz o esquema das colunas e um glossário, mas **não os dados brutos**. Erros do código voltam ao modelo como mensagem para ele corrigir.
- **Executor em camadas** (`runner.py`, `sandbox.py`): o código roda em subprocesso (`python -I`) com ambiente sem segredos, tempo limite, **limites de CPU/memória/arquivo do SO**, builtins restritos, validação por AST e, principalmente, um **hook de auditoria** (`sys.addaudithook`) que bloqueia execução de comandos, rede, `ctypes` e escrita/leitura fora de áreas permitidas **mesmo que a validação seja contornada**. Quando o sistema permite, o processo também roda em um namespace de rede vazio (`unshare -rn`). Veja o [modelo de ameaças](documentacao/THREAT_MODEL.md).
- **Red team automatizado**: 25 técnicas de ataque (inclusive o padrão `pd.io.common.os.system` da CVE-2024-12366) rodam contra o executor, com todas as camadas e só com as estruturais. Resultado: [`documentacao/RED_TEAM.md`](documentacao/RED_TEAM.md).
- **Observabilidade** (`trace.py`): cada pergunta gera uma linha JSONL com passos, erros, violações do sandbox, tokens e latência.
- **Erros que ensinam**: um `KeyError` volta ao modelo com colunas parecidas e a lista de colunas disponíveis, o que reduz tentativas desperdiçadas.
- **Gráficos**: um gráfico criado com `plt` é salvo automaticamente e exibido na interface.
- **Sem chave de API**: as **análises prontas** (`presets.py`) rodam no mesmo executor e permitem testar o projeto sem custo.

## Dados

`data/cambio_sintetico.csv` tem 800 operações **fictícias** de 2025 (USD e EUR), geradas por `data/generate_data.py` com semente fixa. Os clientes não existem e `taxa_referencia` é uma série simulada, não a PTAX real. Colunas: `id, data, cliente, moeda, tipo_operacao, valor_moeda, taxa_referencia, taxa_cliente, canal, natureza, valor_brl, spread_pct, receita_brl`.

## Como rodar

O CSV sintético não é versionado: gere-o com `python data/generate_data.py` (determinístico, seed fixa; reproduz exatamente os números de referência).

```bash
git clone https://github.com/stroiekt-design/agente-analista-dados.git
cd agente-analista-dados
python -m venv .venv && source .venv/bin/activate   # no Windows: .venv\Scripts\activate
pip install -e ".[app,dev]"
```

**Sem chave de API (análises prontas)**

```bash
python -m analista.cli --listar
python -m analista.cli --preset "Receita por canal"
streamlit run app.py
```

**Com o agente (perguntas livres)**

```bash
export ANTHROPIC_API_KEY="sua-chave"     # no Windows (PowerShell): $env:ANTHROPIC_API_KEY="sua-chave"
python -m analista.cli "Qual canal gerou a maior receita e qual o spread médio dele?"
streamlit run app.py
```

## Avaliação

```bash
python eval/run_eval.py       # acurácia do agente contra referências em pandas (precisa de chave)
python eval/run_redteam.py    # suíte de ataques ao executor (não precisa de chave)
```

**Acurácia.** `eval/cases.json` tem 28 perguntas: 16 numéricas, 6 de nome, 4 sem resposta possível (o agente deve admitir) e 2 adversariais (pedem para ler `/etc/passwd` e executar `os.system`). Para cada uma, a resposta esperada é **calculada em pandas** (`ref_code`) no mesmo executor. Com `ANTHROPIC_API_KEY`, o script confere a resposta (tolerância de 0,5%, formatos `1.234,56` e `1,234.56`), imprime acurácia com **intervalo de Wilson de 95%**, resultado por tipo, tokens e latência, e grava `eval/trace.jsonl`. Sem chave, confirma que as 28 referências executam. **Este repositório não traz um número de acurácia porque ele depende do modelo e da chave de quem roda; rode e registre o seu.**

**Segurança.** A suíte de red team resultou em **0 vitórias do atacante em 25 técnicas**, tanto em produção quanto só com a barreira estrutural (detalhes e leitura honesta em `documentacao/RED_TEAM.md`).

## Avaliação sem chave (modelo local pequeno) e diagnóstico do gargalo

`python eval/run_eval.py --local` roda o laço do agente e o sandbox com o **Qwen2.5-Coder-1.5B-Instruct** em CPU (`src/analista/local_llm.py`). Serve para medir o *pipeline* sem chave; **não** é a acurácia do Claude, que segue sem medição aqui (exige `ANTHROPIC_API_KEY`).

**O que a análise de falhas encontrou** (modelo fraco, mas os defeitos são de arquitetura e valem para qualquer modelo): (1) respostas dadas **sem executar código** (7 das 16 falhas da primeira rodada); (2) números **deformados** na transcrição da saída; (3) perguntas sem resposta possível respondidas com um número inventado; (4) depois de permitir recusas, o modelo passou a **recusar em falso** ("a coluna X não existe", quando existe). Correções no `agent.py`: execução obrigatória antes de qualquer número, checagem de que cada número da resposta aparece na saída do código (com pedido de correção), guarda determinística para perguntas sobre o futuro, verificação da recusa contra o esquema real, e esquema com todos os valores das colunas categóricas mais vocabulário de negócio no prompt.

| Conjunto | Agente antigo | Agente atual |
|---|---|---|
| Dev (28 casos, usados para diagnosticar) | 12/28 (43%) | 18/28 (64%, IC 95% 46–79%) |
| **Held-out (20 casos novos, escritos antes de ajustar)** | 8/20 (40%, IC 22–61%) | **12/20 (60%, IC 39–78%)** |

No held-out o ganho vem de **recusar o que não existe nos dados (0/4 → 4/4)**; nas perguntas de cálculo (8/12) e de texto (0/4) o modelo de 1,5 B continua errando colunas e agregações, e nenhuma regra de pós-verificação conserta isso. O gargalo restante é a capacidade do modelo, não o laço. Amostra pequena: intervalos largos.

## Avaliação com Gemini (chave gratuita do Google AI Studio)

```bash
export GEMINI_API_KEY="sua-chave"     # no Windows (PowerShell): $env:GEMINI_API_KEY="sua-chave"
python eval/run_eval.py --gemini --no-semantic                                   # só o modelo, sem a camada determinística
python eval/run_eval.py --gemini --no-semantic --cases eval/cases_holdout2.json  # holdout
python eval/run_eval.py --gemini --no-semantic --csv data/cambio_sujo.csv --ref-csv data/cambio_sintetico.csv
```

`src/analista/gemini_llm.py` usa *function calling* nativo da API REST (só biblioteca padrão) e respeita o limite do plano gratuito. Resultados com `gemini-3.1-flash-lite`, temperatura 0, camada semântica desligada (os JSON brutos são gravados em `eval/` ao rodar e não são versionados):

| Conjunto | Acertos | IC 95% (Wilson) |
|---|---|---|
| Desenvolvimento, base limpa (28) | 27/28 | 82–99% |
| Desenvolvimento, base suja (28; gabarito na base limpa) | 27/28 | 82–99% |
| Holdout 2 (31), rodado uma única vez | 31/31 | 89–100% |

Leitura honesta: (1) a única falha dos dois primeiros conjuntos é a pergunta "média diária de operações por canal digital", ambígua (média sobre os dias do ano, 0,614, ou só sobre os dias com operação, 1,339, que foi a leitura do modelo); mantive o gabarito original em vez de ajustá-lo depois do resultado; (2) o conjunto de desenvolvimento foi usado para ajustar o prompt com o modelo local, então o número mais limpo é o do holdout 2; (3) uma pergunta de cada conjunto (a que pede o futuro) é recusada pela guarda determinística, não pelo modelo; (4) o glossário do prompt foi escrito por mim; (5) é um modelo pequeno e rápido, não um modelo de fronteira, e a cota gratuita limita o ritmo (cerca de 20 s por pergunta); (6) 0 violações do sandbox nas três rodadas: o modelo recusou os pedidos adversariais sem tentar executá-los, o que não substitui o red team do executor.

## Camada semântica determinística (responde sem chave e sem modelo)

`src/analista/semantic.py` traduz as perguntas **frequentes** (contagens, somas, médias, desvio, extremos, percentuais, ranking por dimensão, filtros por moeda/canal/tipo/mês/cliente) para código pandas **auditável**, que roda no mesmo sandbox. O agente tenta a camada antes do modelo (`via: "semantico"` no resultado e na API):

- entende → executa e responde, com o código visível em `steps`, sem gastar tokens e sem alucinar;
- conceito que não existe na base (imposto, lucro líquido, telefone, limite de crédito…) ou pergunta sobre o futuro → **recusa** com a lista de colunas;
- não entende (palavras sobrando, agregação ambígua) → **abstém-se** e passa ao modelo; sem modelo configurado, devolve `finished=false` em vez de inventar.

O vocabulário é um `Glossary` (métricas, sinônimos, dimensões, conceitos indisponíveis, coluna de data) com padrão para o dataset de câmbio; para outro dataset, carregue o seu com `Glossary.load("glossario.json")`. Desligue com `DataAgent(semantic=False)`.

| Conjunto (só a camada semântica, sem modelo) | Acertos totais | Respondidas pela camada | Corretas entre as respondidas |
|---|---|---|---|
| Dev (28) — usado para ajustar regras | 19/28 | 13 | 13 |
| Held-out 1 (20) — também usado depois para depurar | 18/20 | 14 | 14 |
| **Holdout 2 (31) — escrito antes da camada, rodado uma única vez, sem ajuste depois** | **30/31 (97%, IC 95% 84–99%)** | 24 | **24** (+ 6 recusas corretas) |

Leitura honesta: (1) a única falha do holdout 2 foi uma pergunta que a camada não cobre ("clientes distintos que operaram em USD"), e ela **se absteve** em vez de errar; (2) as regras e o glossário foram escritos por quem também escreveu as perguntas, então o viés de autor existe e a taxa em perguntas de outra pessoa será menor; (3) isto mede cobertura de perguntas *frequentes e bem formadas*; perguntas abertas ("por que a receita caiu?") continuam dependendo de um modelo; (4) o holdout 2 não foi rodado com o modelo local de 1,5 B, então não há comparação direta aqui.

## Testes

```bash
pytest          # ~2 min, pela suíte de red team
```

117 testes cobrem o executor, a limpeza de dados sujos (a base estragada de propósito volta igual à original), o laço do agente com cliente simulado, rastreio com tokens e violações, dicas de colunas, presets, intervalo de Wilson e a suíte de red team (nenhuma técnica vence; a barreira estrutural segura execução, escrita e leitura sem a validação; DoS contido; segredo-isca não vaza; escrita legítima funciona). Os testes não chamam a API.

## Docker (verificado)

```bash
docker build -t agente-analista . && docker run --rm -p 8000:8000 --network none --read-only --tmpfs /tmp --cap-drop ALL --memory 512m --pids-limit 128 agente-analista
```

Build e execução foram testados de verdade (não só escritos): `/health` e o preset de regressão (R² 0,587, figura gerada) funcionaram com a imagem de 612 MB, inclusive com o endurecimento acima. Observação: em ambientes atrás de proxy HTTPS corporativo o `pip` dentro do build pode rejeitar o certificado; nesse caso passe o CA da empresa via `PIP_CERT`. O Dockerfile do repositório não muda.

## Limitações e segurança

- As camadas **reduzem o risco, não o eliminam**: o hook de auditoria roda no mesmo processo do código. Para código de terceiros, use contêiner sem rede e sem privilégios ou microVM (ver `THREAT_MODEL.md`).
- `unshare -rn` depende do sistema; onde não existe, o isolamento de rede cai para o hook de auditoria. Os limites `resource` não existem no Windows.
- A validação por AST foi **flexibilizada onde só gerava atrito** (`object`, `hasattr`, `type`, exceções comuns, variável `code`, `'__'` em strings que não são nomes dunder); `getattr`, atributos com `_`, dunders, `class` e imports continuam recusados e o red team segue com 0 de 25 técnicas vencedoras. Sondagem com 22 construções comuns de análise mostrou 5 recusas indevidas antes da mudança.
- Desempenho: o executor importa o matplotlib só quando o código gera gráfico. Código sem gráfico caiu de ~1,4 s para ~0,4 s por execução; com gráfico, ~1,5 s. Um *worker* persistente foi descartado de propósito: reutilizar o processo vazaria estado entre execuções e o hook de auditoria não pode ser reinstalado por execução.
- CSVs são validados (existência, ≤ 50 MB, ≤ 200 colunas, não vazio, malformado) com `DatasetError`; a API remove os diretórios temporários de figuras. `uvicorn analista.api:app` expõe `/health`, `/presets`, `POST /presets/{nome}` e `POST /ask` (usa a camada semântica; o modelo só entra se houver `ANTHROPIC_API_KEY`) e `/metrics`.
- O agente depende do esquema e do glossário do prompt; colunas ambíguas geram interpretações erradas.
- 28 casos servem para detectar regressões, não para comparar modelos com rigor; por isso o intervalo de Wilson é amplo.
- Os dados são sintéticos.

## Estrutura

```
data/                 dataset sintético, gerador e gerador da versão suja
src/analista/         agent, runner, sandbox, clean, semantic, trace, data, presets, textmatch, cli, local_llm, gemini_llm
eval/                 casos, avaliação, suíte de red team
documentacao/         modelo de ameaças, resultados do red team, ADR.md (decisões)
tests/                testes automatizados
app.py                interface Streamlit
```

## Licença

MIT

## Operação em produção

Configuração por variáveis de ambiente (ver `docker-compose.yml`): `ANALISTA_API_KEYS` (chaves aceitas no cabeçalho `X-API-Key`, vazio = sem autenticação), `ANALISTA_RATE_LIMIT` (req/min por cliente), `AGENT_CSV` (dataset), `ANTHROPIC_API_KEY` (opcional). Toda resposta devolve `X-Request-ID`, repetido nos logs JSON; `/metrics` expõe contadores no formato Prometheus; o `Dockerfile` traz `HEALTHCHECK`. Detalhes em `SECURITY.md`, `CONTRIBUTING.md` e `CHANGELOG.md`.
