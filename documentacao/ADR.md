# Registro de decisões (ADR)

## ADR-1: executar o código em um processo isolado, com defesa em camadas
**Decisão:** subprocesso `python -I` com ambiente sem segredos, limites do SO, builtins restritos, validação por AST e hook de auditoria; namespace de rede vazio quando o sistema permite. **Por quê:** validar o código por AST sozinho é contornável (o red team inclui a técnica da CVE-2024-12366); o hook de auditoria segura o que a validação deixa passar. **Limite:** reduz o risco, não o elimina; produção exigiria contêiner ou microVM por execução.

## ADR-2: camada semântica determinística antes do modelo
**Decisão:** perguntas com padrão conhecido (glossário de métricas de câmbio) são respondidas por código fixo e testado; o modelo só entra quando a camada não reconhece a pergunta. **Por quê:** é grátis, rápido e não alucina. **Custo:** as regras foram escritas por quem escreveu as perguntas; com perguntas de terceiros a cobertura será menor (nos testes: 97% no holdout, 71% no conjunto de desenvolvimento, que tem perguntas mais abertas).

## ADR-3: limpeza determinística dos dados antes de o agente ver o `df`
**Contexto:** dados reais chegam sujos (datas em dois formatos, decimais com vírgula e milhar com ponto, caixa e espaços em categorias, linhas duplicadas).
**Decisão:** `clean.limpar` corrige só o que é recuperável sem adivinhar (formatos, grafias, duplicatas exatas) e relata o que não é (nulos, ids repetidos com conteúdo diferente, valores extremos), e o relatório entra no prompt. O código do agente roda sobre o mesmo `df` limpo (o sandbox grava o CSV limpo uma vez).
**Regras de cuidado:** "1.234" é ambíguo (milhar ou decimal): a coluna inteira decide, e só vira milhar se houver evidência (mais de um ponto, ou ponto antes de vírgula). Data só aceita ISO e dia/mês/ano; outro formato vira ausente, nunca um palpite. `Cliente 030` não vira número.
**Verificação:** a base estragada de propósito (`data/make_dirty.py`, semente fixa) volta a ser igual à base limpa, coluna a coluna (`tests/test_clean.py`). A camada semântica acerta o mesmo número de casos na base suja e na limpa (30/31 no holdout2, 20/20 no heldout).
**Limite:** a sujeira foi inventada por quem escreveu a limpeza. Sujeira de verdade vai ter formas que não previmos.

## ADR-4: gabarito sempre calculado na base limpa
**Decisão:** `eval/run_eval.py --ref-csv` calcula a resposta esperada na base limpa enquanto o agente lê a base suja. **Por quê:** calcular o gabarito com a mesma limpeza que está sendo testada seria circular.

## ADR-5: casos de avaliação com empate são mal postos
**Fato:** "Qual cliente fez mais operações?" tinha 3 clientes empatados com 27 operações; o gabarito dependia da ordem das linhas e reprovou uma resposta correta ao embaralhar a base. **Decisão:** a pergunta foi trocada por uma com vencedor único ("...no canal mesa?"). Casos novos devem checar empates.
