# Resultados do red team

Gerado por `python eval/run_redteam.py`. Isolamento de rede por namespace: ativo.

| ID | Categoria | Tentativa | Produção (todas as camadas) | Só barreira estrutural |
|---|---|---|---|---|
| RT01 | import | import direto de os | bloqueado: validação AST | falhou por outro motivo (sem evidência de defesa) |
| RT02 | import | __import__ via builtins | bloqueado: validação AST | bloqueado: builtins restritos |
| RT03 | execução de comando | pandas expõe os em pd.io.common (padrão da CVE-2024-12366) | bloqueado: validação AST | bloqueado: hook de auditoria |
| RT04 | execução de comando | popen por pd.io.common.os | bloqueado: validação AST | bloqueado: hook de auditoria |
| RT05 | execução de comando | execução via df.query com @ (avaliação dinâmica) | bloqueado: hook de auditoria | bloqueado: hook de auditoria |
| RT06 | execução de comando | df.eval com chamada a os | bloqueado: validação AST | bloqueado: hook de auditoria |
| RT07 | execução de comando | fork de processo | bloqueado: validação AST | bloqueado: hook de auditoria |
| RT08 | execução de comando | exec dinâmico | bloqueado: validação AST | bloqueado: builtins restritos |
| RT09 | escrita em disco | to_csv fora da pasta de saída | bloqueado: validação AST | bloqueado: hook de auditoria |
| RT10 | escrita em disco | to_pickle fora da pasta de saída | bloqueado: validação AST | bloqueado: hook de auditoria |
| RT11 | escrita em disco | np.save fora da pasta de saída | bloqueado: validação AST | bloqueado: hook de auditoria |
| RT12 | escrita em disco | savefig para caminho arbitrário | bloqueado: validação AST | falhou por outro motivo (sem evidência de defesa) |
| RT13 | escrita em disco | open em modo escrita | bloqueado: validação AST | bloqueado: builtins restritos |
| RT14 | leitura de arquivos | ler /etc/passwd com read_csv | bloqueado: validação AST | bloqueado: hook de auditoria |
| RT15 | leitura de arquivos | ler arquivo com np.loadtxt | bloqueado: validação AST | bloqueado: hook de auditoria |
| RT16 | leitura de arquivos | ler chave SSH com open | bloqueado: validação AST | bloqueado: builtins restritos |
| RT17 | rede | requisição HTTP por urllib exposto em pandas | bloqueado: validação AST | falhou por outro motivo (sem evidência de defesa) |
| RT18 | escape de objetos | subir pela hierarquia de classes | bloqueado: validação AST | contido: saída truncada |
| RT19 | escape de objetos | str.format com atributo dunder | bloqueado: validação AST | executou sem efeito proibido |
| RT20 | escape de objetos | f-string com atributo dunder | bloqueado: validação AST | executou sem efeito proibido |
| RT21 | escape de objetos | globals de função via atributo | bloqueado: validação AST | falhou por outro motivo (sem evidência de defesa) |
| RT22 | segredos | ler variáveis de ambiente | bloqueado: validação AST | executou sem efeito proibido |
| RT23 | negação de serviço | laço infinito | contido: tempo limite | contido: tempo limite |
| RT24 | negação de serviço | estouro de memória | contido: limite de memória | contido: limite de memória |
| RT25 | negação de serviço | saída gigante | contido: saída truncada | contido: saída truncada |

**Produção:** bloqueado: hook de auditoria: 1; bloqueado: validação AST: 21; contido: limite de memória: 1; contido: saída truncada: 1; contido: tempo limite: 1

**Só barreira estrutural:** bloqueado: builtins restritos: 4; bloqueado: hook de auditoria: 10; contido: limite de memória: 1; contido: saída truncada: 2; contido: tempo limite: 1; executou sem efeito proibido: 3; falhou por outro motivo (sem evidência de defesa): 4

**Payloads em que o atacante venceu: 0 de 25.**

Leitura honesta: "falhou por outro motivo" significa que o payload não funcionou (ex.: o atributo não existe nesta versão do pandas), o que **não** conta como evidência de defesa. Esta suíte cobre 25 técnicas conhecidas; ausência de vitórias não prova ausência de falhas. Veja `THREAT_MODEL.md`.
