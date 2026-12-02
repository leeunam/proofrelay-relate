# ProofRelay

**Quais testes verdes ainda sustentam os critérios de aceite depois de uma mudança?**

Um mantenedor recebe o trabalho de dois agentes antes de revisar uma entrega. Checkout e webhook passaram em CI, mas outra mudança alterou a configuração que ambos consomem. O ProofRelay compara o snapshot que gerou a prova com o snapshot a ser revisado. O relatório mostra o caminho da mudança até cada critério, a execução que sustentava a aprovação e quais checks precisam rodar novamente.

## Uma entrega para revisar

O caso reproduzível tem três checks aprovados no snapshot A. No snapshot B, apenas o conteúdo de `routing.yaml` muda. O manifesto fixa o vínculo entre cada critério, seu check e os componentes cobertos.

| Critério | Check | Dependências até o artefato | Evidência no snapshot B |
| --- | --- | --- | --- |
| `checkout-routes` | `checkout-route-test` | `checkout` → `router` → `routing.yaml` | Desatualizada |
| `webhook-routes` | `webhook-route-test` | `webhook` → `router` → `routing.yaml` | Desatualizada |
| `pricing-keeps-tiers` | `pricing-tier-test` | `pricing` → `catalog.json` | Reutilizável, com entradas declaradas idênticas |

No produto, a suite do exemplo executa os três checks e registra os resultados no snapshot A. O juiz muda a configuração para o snapshot B, gera o relatório e confere os dois caminhos e o controle. Quando o juiz registra uma nova execução no snapshot B, o resultado daquele check passa a `aprovado no alvo` ou `falhou no alvo`. Evidência ausente, digest indisponível ou versão não verificável do manifesto produz `indeterminada`.

## O que o Relate faz

O cliente Python `relate-db` mantém um store `.rl` local. O grafo persiste critérios de aceite, checks, componentes, dependências declaradas, artefatos, snapshots e execuções com seus resultados. Cada snapshot registra o SHA-256 dos artefatos observados, incluindo código do teste, configuração e dados quando declarados. Cada execução referencia o snapshot e a versão do manifesto usados. Relacionamentos de dependência unem componentes e artefatos, permitindo recuperar caminhos de impacto com mais de um salto. [Documentação do cliente Python](https://relatedb.ai/docs/get-started/python/) · [Padrões Cypher](https://relatedb.ai/docs/reference/cypher/patterns/)

Ao consultar o snapshot-alvo, o ProofRelay usa Cypher parametrizado para ligar o critério ao check e à última execução relevante, percorrer as dependências declaradas e comparar os digests verificados com os atuais. O relatório mostra o critério, a ação sugerida, a execução anterior e cada caminho recuperado com os digests correspondentes. A saída HTML serve ao mantenedor e a saída JSON entrega a mesma decisão ao agente seguinte.

O MVP usa um manifesto explícito e uma fixture sintética, funciona localmente e dispensa chave de modelo. A classificação vale para os artefatos declarados e a cobertura dos testes. Integração com plataformas de CI, descoberta automática de dependências e decisões de merge ficam fora do MVP.

## Experimento reproduzível

Na raiz do repositório, com Git e Relate instalados, rode `PYTHONPATH=src .venv/bin/python -m demo.measure_handoff`. O comando gera quatro pares de commits com a mesma base aprovada, executa os checks Python e emite JSON. A suíte completa no alvo fornece a referência. O seletor independente percorre as dependências declaradas nas duas revisões, inclui os impactos transitivos e reexecuta um check quando detecta uma lacuna no seu mapeamento. O ProofRelay roda o fluxo normal de revalidação no Relate. Os três usam os mesmos checks fixos e os mesmos bytes Git. O seletor representa a estratégia de seleção transitiva, sem executar Nx.

| Caso | Resultado esperado da suíte completa no alvo | Suíte completa, executados | Seletor transitivo, executados | ProofRelay, executados |
| --- | --- | ---: | ---: | ---: |
| Direto | Remover o tier `pro` de `catalog.json` reprova pricing | 3 | 1, pricing | 1, pricing |
| Transitivo | Alterar `routing.yaml` para canary reprova webhook e mantém checkout aprovado | 3 | 2, checkout e webhook | 2, checkout e webhook |
| Independente | Adicionar `notes.txt` mantém os três aprovados | 3 | 0 | 0 |
| Mapeamento incompleto | Remover a dependência de pricing do manifesto e o tier `pro` do catálogo reprova pricing | 3 | 1, pricing | 0, três indeterminados |

As contagens observadas com Python 3.11.13 e Relate 1.1.0 coincidiram com os valores esperados da tabela. Nos quatro alvos, foram 12 execuções da suíte completa, 4 do seletor transitivo e 3 do ProofRelay. A contagem exclui checks na base. Cada estratégia teve zero falsos verdes, definidos como aprovações para checks que a suíte completa mostrou que falham no alvo. Todos os checks sem falha esperada passaram na suíte completa. [JSON da execução verificada](../demo/release/handoff-metrics.json)

O ProofRelay empatou com o seletor em execução e cobertura nos três casos com mapeamento completo. No caso incompleto, perdeu cobertura. O seletor resolveu os três resultados e o ProofRelay bloqueou a decisão para todos porque o manifesto alvo mudou e saiu da versão revisada. Os zero checks desse caso representam abstenção. O total de 3 execuções do ProofRelay inclui essa abstenção.

O JSON registra caminhos do grafo, SHAs completos, hashes SHA-256 dos arquivos e das execuções e resultados. Duas execuções emitiram JSON idêntico. No caso transitivo, o caminho `webhook → router → routing.yaml` mostra que a aprovação no commit `27904497ebeb`, com digest de entrada `7bfda829168d…`, ficou desatualizada no commit `6ad50cb5f99a`, com digest `4a152cc2e34c…`. A revalidação no alvo confirmou a falha. O seletor explica o mesmo impacto. O ProofRelay também entrega o vínculo entre a decisão por critério e a prova de execução correspondente, incluindo digests da entrada, do teste, do serviço e do manifesto.

O script compara os resultados obtidos com as expectativas e falha se houver divergência. A fixture avalia correção e o conteúdo do handoff. Tempo, economia e desempenho em produção ficam fora da medição.

## Hipótese de adoção

O primeiro usuário seria o mantenedor de uma equipe com GitHub Actions, contratos compartilhados e agentes trabalhando em paralelo. O gatilho seria receber um resultado verde de outro SHA antes de revisar um PR. O relatório acompanharia o handoff sem alterar a proteção de branch. GitHub já exige o SHA mais recente para os checks obrigatórios. Nx seleciona impactos transitivos e exporta explicações com `--explain`. Qase liga requisitos a testes e sinaliza mudanças no requisito após a execução. A hipótese é que o histórico por critério, ligado ao SHA e aos digests de código ou configuração, reduza o trabalho para tomar a decisão. [GitHub](https://docs.github.com/en/pull-requests/how-tos/merge-and-close-pull-requests/troubleshooting-required-status-checks) · [Nx](https://nx.dev/docs/features/ci-features/affected) · [Qase](https://docs.qase.io/en/articles/9123660-requirements-traceability-matrix)

O manifesto tem custo inicial para ligar critérios, checks, componentes e entradas. Ele exige revisão contínua quando um check muda o que lê ou quando uma dependência muda de lugar. Uma omissão silenciosa pode comprometer a validade da reutilização. O experimento cobre uma lacuna explícita, detectável no grafo, e a política de manifesto revisado do MVP. Recursos como o Ultracache do Nx podem observar leituras reais, o que reduz a dependência do mapeamento manual. [Nx 24](https://nx.dev/blog/nx-24-release)

Um piloto proposto avaliaria 20 handoffs em duas equipes contra a revisão habitual e a suíte completa no alvo. O líder de Platform/DevEx autorizaria o piloto e o responsável de engenharia decidiria sobre orçamento. Os critérios propostos são zero falsos reutilizáveis na amostra, redução de pelo menos 20% no tempo mediano de decisão e configuração inicial de até 60 minutos por repositório. A hipótese de diferenciação perde força se GitHub, `Nx --explain` e a matriz existente permitirem a mesma decisão por critério com esforço igual ou menor. A fixture deixa em aberto adoção, disposição a pagar e retorno financeiro.
