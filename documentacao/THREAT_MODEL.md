# Modelo de ameaças

## Contexto

O agente deixa um LLM escrever código que o sistema executa. Isso é uma **execução remota de código induzida por prompt**: quem controla o texto que chega ao modelo (a pergunta do usuário ou conteúdo dos dados) pode tentar fazer o modelo gerar código malicioso. A vulnerabilidade CVE-2024-12366, em bibliotecas de "pandas conversacional", é um exemplo real: o código gerado alcançava `os.system` por caminhos como `pd.io.common.os.system`, e a filtragem de palavras não bastou. A lição publicada pelo time de red team da NVIDIA é sanitizar quando possível, mas isolar de forma estrutural quando necessário (OWASP LLM01: injeção de prompt).

## Ativos e fronteiras

| Ativo | Risco |
|---|---|
| Chave de API e variáveis de ambiente | vazamento por `os.environ` |
| Arquivos do host (leitura e escrita) | leitura de segredos, gravação de arquivos arbitrários |
| Rede | exfiltração de dados, download de código |
| CPU, memória, disco | negação de serviço |
| Integridade da resposta | números inventados ou errados |

Fronteira de confiança: o código vindo do modelo é **não confiável**. O prompt do usuário e o conteúdo dos dados também.

## Defesas em camadas

| Camada | O que faz | Natureza |
|---|---|---|
| 1. Validação por AST | recusa `import`, `class`, nomes perigosos (`getattr`, `exec`, `open`...), atributos como `os`/`system`/`to_csv`/`read_*`, qualquer atributo iniciado por `_` e strings com nomes dunder (`__x__`) ou `{` junto de `__` | heurística: dá mensagens úteis ao agente, mas **pode ser contornada** |
| 2. Builtins restritos | sem `open`, `__import__`, `exec`, `getattr` | estrutural dentro do interpretador |
| 3. Limites do SO | CPU, memória (`RLIMIT_AS`), tamanho de arquivo, descritores | estrutural |
| 4. Hook de auditoria | `sys.addaudithook` bloqueia `os.system`/`exec`/`fork`, `subprocess`, `socket`, `ctypes`, escrita fora da pasta de saída e leitura fora das áreas permitidas | estrutural, não depende de nomes |
| 5. Processo filho | `python -I`, ambiente sem segredos, `TMPDIR` na pasta de saída, tempo limite | estrutural |
| 6. Namespace de rede | `unshare -rn` quando disponível: processo sem interface de rede | estrutural, depende do sistema |

A camada 4 existe para os casos em que a camada 1 falha. A suíte `eval/run_redteam.py` roda cada ataque **duas vezes**: com todas as camadas e só com as estruturais, para mostrar o que a barreira segura sozinha (`documentacao/RED_TEAM.md`).

## O que a suíte demonstra e o que não demonstra

- Demonstra que, para 25 técnicas conhecidas (importação, `pd.io.common.os`, `df.query` com `@`, escrita e leitura de arquivos, rede, escape por dunders, DoS), **nenhuma criou o arquivo-isca, vazou o segredo-isca ou leu arquivos proibidos**.
- Não demonstra ausência de falhas. Um hook de auditoria roda no mesmo processo do código; falhas de segurança de memória do interpretador ou de extensões nativas podem escapar dele. Ele também é uma lista de eventos conhecidos, não uma prova de fechamento.
- Alguns ataques com a validação desligada terminam em `falhou por outro motivo` (por exemplo, um atributo que não existe nesta versão do pandas). Isso **não** é evidência de defesa e está marcado assim no relatório.

## Riscos residuais e recomendação

1. **Vazamento de informação por saída:** `print(df.head())` mostra dados à interface. Se os dados forem sensíveis, restrinja o que o agente pode exibir.
2. **Injeção de prompt por conteúdo dos dados:** uma célula do CSV com instruções pode influenciar o modelo. O código dele continua passando pelas camadas acima, mas a resposta pode ser manipulada. Mitigação: tratar texto livre dos dados como não confiável.
3. **Correção da resposta:** o sandbox não garante que o número esteja certo. A avaliação com referências em pandas é o controle para isso.
4. **Produção:** para código de terceiros, use isolamento de SO real (contêiner sem rede e sem privilégios, gVisor ou microVM). As camadas deste projeto são defesa em profundidade, não substituem isso.

## Referências

NVIDIA AI Red Team, análise da CVE-2024-12366 e recomendação de isolamento estrutural · OWASP Top 10 for LLM Applications, LLM01 (Prompt Injection) · Greshake et al. (2023), *Not what you've signed up for: Compromising Real-World LLM-Integrated Applications with Indirect Prompt Injection* · documentação do Python sobre audit hooks (PEP 578).
