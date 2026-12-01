> **Current release contract (2026-11-02):** Local Windows development uses `stable-15jun`; OCI production runs `main`. Merged PRs deploy automatically after successful CI and the production workflow certifies the exact release identity. The roadmap and diagnosis snapshots below are dated historical planning/evidence, not a verified current open-issue inventory. Confirm current priorities in GitHub Issues and current release documentation before acting.

# Roadmap - SGI v2

> **Última Atualização:** 01/12/2026 (baseline vivo em [`docs/ROADMAP.md`](docs/ROADMAP.md); inclui Hardening Fase 1, Borda Cloudflare Free, Fase 2 Host OCI e remediação de 100 alertas CodeQL/Semgrep OSS).
> **Roadmap vivo:** [`docs/ROADMAP.md`](docs/ROADMAP.md). O diagnóstico de 29/10 é histórico, não backlog técnico vigente.
> **Alembic Head Vigente:** `20261114_perf_query_indexes` (72 revisões lineares encadeadas).
> **Branch Mandatória:** `stable-15jun`.

## Snapshot historico de baseline e entregas (29/10/2026)

- **Funcionalidades de Produto Entregues em `stable-15jun`:**
  - **Analysis Engine (#360) & Camada de IA (#361):** Motor determinístico DB-first de diagnóstico de diversificação e concentração integrado à camada de IA explicativa em linguagem natural (`frontend/src/pages/AnalisePage.tsx`).
  - **Autenticação Google OAuth 2.0 e MFA TOTP (#97):** Login social e segundo fator via TOTP implementados e migrados no schema (`20261022_auth_oauth_mfa`).
  - **Gaveta Consolidada de Detalhe de Ativo (#58 / #351):** `frontend/src/components/portfolio/AssetDetailDrawer.tsx` com abas dinâmicas de visão geral, indicadores adaptados por classe, histórico e proventos.
  - **Simuladores e Calculadoras Financeiras (#359):** Calculadora de aportes futuros (`IncomeCalculatorPage.tsx`) e comparador de Renda Fixa (`FixedIncomeCalculatorPage.tsx`) operando em `/carteira/ferramentas/*`.
  - **Taxonomia Canônica de Renda Fixa (#355):** Normalização fiscal automática derivada do tipo de produto, títulos com emissores integrados e liquidez diária.
  - **Catálogo e Cotações Internacionais (`366ae927`):** Suporte nativo a Stocks e ETFs globais no bootstrap e pipeline de preços.
  - **Tabela Oficial de Proventos (`dea616ee`):** Exibição de proventos com tipo, data com, data pagamento e valor unitário líquido.
- **Relatório de Diagnóstico de Melhorias:** As 19 oportunidades técnicas mapeadas para as próximas rodadas estão detalhadas em [`docs/DIAGNOSTICO_OPORTUNIDADES_MELHORIA.md`](docs/DIAGNOSTICO_OPORTUNIDADES_MELHORIA.md), com prioridades categorizadas de P1 a P3 (incluindo saldo de vendas pós-split e expansão do `PortfolioAccessContext`).

## Plano de trabalho registrado em 29/10/2026 (historico; nao e fila atual confirmada)

- O ambiente unico de validacao assistida e o Compose `sig-v2`, publicado pelo Cloudflare Tunnel. Toda alteracao destinada aos usuarios deve ser publicada nessa imagem; nao usar `sgi-usertest`.
- #355 tem contratos estruturados, associacao por termos equivalentes, prefill de Resumo/Tesouro e fluxos CSV. A rodada atual remove a escolha manual de tratamento fiscal e o campo separado de emissor; liquidez diaria oculta e limpa carencia.
- #359 compara titulos por tipo de produto. O tratamento fiscal vem automaticamente da taxonomia; premissas, fontes e limites estao em `docs/TOOLS_CALCULATORS.md`.
- A navegacao de ambas as simulacoes foi agrupada em **Ferramentas**, com **Calculadora** e **Simulador RF** como subpaginas. As rotas existentes foram preservadas; o grupo abre automaticamente nas rotas de ferramentas.
- Os campos agora associam dicas aos controles, os resultados anunciam um resumo atualizado a leitores de tela e as tabelas com rolagem horizontal receberam regiao nomeada e foco por teclado. Testes de acessibilidade focados: 6/6; typecheck aprovado.
- Testes focados da rodada: frontend 31/31, backend de contratos 20/20, typecheck e build de producao aprovados. Commit publicado e imagens aplicadas em `sig-v2`.
- A validacao visual desktop/mobile e acessibilidade segue pendente de uma sessao de navegador disponivel. Readiness/certificacao de dados reais nao e gate para esta validacao assistida, conforme decisao do usuario.
- Verificacao operacional posterior encontrou no detalhe do ativo uma chamada antiga de Proventos retornando 404; a tela principal usa o contrato canonico. A correcao do detalhe esta neste bloco.
- Auditoria read-only de precos: as 15 posicoes cotadas da carteira observada tinham preco persistido, atualizado em 16/10 perto do fechamento; nao e cotacao em tempo real. No catalogo inteiro, 2.810/3.677 ativos estao stale, 71 sem preco e 6 com cobertura parcial. Proximo passo: separar ativos efetivamente mantidos das lacunas do catalogo e preparar um plano escopado antes de qualquer sincronizacao.
- IRPF anual respondeu nos endpoints canonicos para 2025 e 2026, limitado as classes suportadas.

## Estado publicado do ambiente — 18/10/2026

- Branch `stable-15jun`; commit de produto `8391474917684caa4e92f30d8b7c00cdb7ac5a28` publicado no remoto e aplicado na stack `sig-v2`. Digests e checagens em `docs/DEVELOPMENT_CONTINUITY.md`.
- Backend e frontend atuais foram aplicados ao projeto Compose existente
  `sig-v2`; banco, Redis e volumes foram preservados. Evidência e digests estão
  em `docs/DEVELOPMENT_CONTINUITY.md`.
- Alembic está em `20261017_fixed_income_contracts`; `/health=200`, endpoints
  de contratos/CSV aparecem na API e a URL pública e seu bundle responderam 200
  na última validação registrada.
- `/ready=503` decorre da divergência entre o SHA/revisão/dataset atuais e o
  evento de certificação anterior. Nenhuma nova certificação foi promovida.
- O navegador integrado não está disponível nesta sessão; a verificação visual
  desktop/mobile permanece pendente. Testes focados do comparador: 15/15;
  typecheck e build de produção passaram após a correção para rejeitar campos
  vazios.

As seções abaixo descrevem fases e snapshots históricos; não são o status
operacional vigente quando divergirem deste bloco.

## Estado histórico do projeto

O SGI v2 está em fase de **pós-GO e hardening arquitetural**, com a baseline
funcional promovida para `main` pela PR #362 e o núcleo DB-first consolidado.
Na sequência, a PR #425 sincronizou `main` em `stable-15jun`. O branch estável
avançou desde então e, na comparação GitHub de 16/10, estava 7 commits à frente
e 0 atrás de `main` (`4948b6b609ddf2e9a0ea51fbec0be4677f4f9985`). O HEAD publicado
é `b37661921e3a8455f45c8b676b28955d6ad3d0ea`.

Estado histórico da identidade runtime certificada em 06/10/2026; não aplicar
ao runtime observado em 16/10/2026:

```text
GO_ASSISTED=true
ready_for_real_data=true
/health=200
/ready=200
```

Na validação de 17/10, as imagens candidatas backend/frontend estavam
implantadas, o head Alembic era `20261016_corp_ev_effective_date`, `/health=200`
e `user_test_readiness` retornou `GO_ASSISTED`, sem blockers/warnings e com zero
escritas. `/ready=503` por divergência do evento persistido anterior. Backup v3
pós-migration, restore isolado e dry-run #384 passaram; o plano aguarda
autorização explícita de execução. O mapa operacional está em
`docs/DEVELOPMENT_BASELINE_2026-10-16.md`.

Branch obrigatória: `stable-15jun`.

## Próximo ciclo de desenvolvimento e testes — governante

1. Atualizar esta documentação factual e criar o novo SHA; cada mudança de SHA
   invalida o plano #384 atual e exige novo backup v3, restore, proof e dry-run.
2. Reconciliar as evidências remotas divergentes da #408: obter o resultado do
   deep scan pós-#413/#419 e estado dos alertas CodeQL em `stable-15jun` e
   `main`; não repetir o workflow completo até localizar a execução existente.
   #83 foi concluída e fechada em 17/10.
3. Revisar a confirmação exata do novo dry-run #384 e executar somente após
   autorização explícita para a identidade apresentada.
4. Concluir GOV-07/#293 e escolher uma entrega de produto. #284 permanece
   backlog de OCI e não participa deste ciclo local.

Baseline operacional atual: `docs/DEVELOPMENT_BASELINE_2026-10-16.md`.

### Estado dos gates de codigo - 17/10/2026

- #408: corpo remoto e comentário remoto têm estados conflitantes sobre a
  confirmação CodeQL; conector disponível não consulta execuções manuais nem
  alertas. Issue permanece aberta até a evidência ser reconciliada.

- Backend: 2.401 testes passaram, 5 foram skipped e nenhum falhou na suite completa, executada em container isolado, com a arvore somente leitura e rede desativada.
- Flake8 e mypy passaram; o mypy analisou 411 arquivos. O Architecture Doctor passou nos 6 checks estaticos.
- O fresh migration gate aplicou todas as revisoes num PostgreSQL 16 descartavel e o drift gate passou; head local: `20261016_corp_ev_effective_date`.
- Frontend: 171 testes, typecheck e lint passaram na validacao de 16/10.
- O checkout continua sem SHA candidato reproduzivel por conter alteracoes locais. A imagem e a certificacao ainda nao foram atualizadas. O proximo passo exige revisar/consolidar o candidato, resolver CodeQL #408 e cumprir backup/restore isolado #83.

## Fase 1 — `PORTFOLIO-TEST-READY` (#303) — CONCLUÍDA

Objetivo concluido: congelar um SHA candidato funcional antes dos gates de dados reais.

Estado:

1. #363 fechado;
2. #352 fechado apos validacao manual do seletor `Tipo de ativo`;
3. #354 preservado fechado;
4. `PORTFOLIO-TEST-READY` registrado formalmente na #303;
5. `ready_for_real_data=false` permaneceu obrigatorio durante este gate
   funcional, antes da promocao persistente posterior da #384.

Não é necessário concluir #149, #351, #360, #361, OAuth, exportações ou calculadoras para fechar #303, desde que indisponibilidades sejam explícitas e não prejudiquem jornada crítica.

## Fase 2 — Proventos (#226) — CONCLUÍDA

A arquitetura e a implementação estão avançadas. O contrato vigente é `pre-prod-dividends-seed.v2`: eventos globais são persistidos exclusivamente em `asset_dividends` e os direitos de carteira são calculados sob demanda a partir das posições históricas, sem materialização por carteira. Já existe prova controlada portfolio-scoped e idempotente.

Decisão:

- aceitar portfolio-scoped como evidência operacional suficiente para o escopo de promoção controlada;
- não executar seed global mecanicamente;
- exigir global controlado somente se #216/#158 identificarem necessidade material nova.

## Fase 3 — gate agregado (#216) — CONCLUÍDA

Benchmarks e câmbio permanecem consolidados. A decisão de #226 foi consumida:
a evidência portfolio-scoped de Proventos é suficiente para a promoção
controlada, sem seed global mecânico. Global controlado só volta ao escopo se
#158 encontrar necessidade material nova.

## Fase 4 — promotion reconciliation (#158) — CONCLUÍDA

Executar apenas o delta necessário sobre SHA/dataset congelados:

- importação controlada se ainda necessária;
- rebuild apenas dos derivados necessários;
- reconciliar patrimônio, lifecycle, snapshots, rentabilidade, Proventos, Tesouro, Renda Fixa e IRPF;
- reconciliar eventos corporativos materiais ao dataset;
- restart/idempotência/persistência;
- eventual contração física somente com backup/gate explícito.

Não repetir destruições/rebuilds já certificados sem novo finding.

Estado: runtime Docker/Postgres, `user_test_readiness`, restart, persistência,
idempotência, eventos corporativos materiais e segurança #269 foram validados
localmente no SHA candidato publicado em `stable-15jun`.

## Fase 5 — OCI (#284) — BACKLOG FUTURO

OCI não faz parte do caminho atual. O escopo abaixo permanece como referência
para retomada futura de infraestrutura/cloud.

Validar:

- `APP_COMMIT_SHA == git rev-parse HEAD`;
- migrations aprovadas;
- Compose e portas;
- `/health` e semântica de `/ready`;
- Cloudflare Tunnel;
- restart/volumes/persistência;
- CPU/RAM/disco;
- segurança/resiliência aplicáveis.

Falhas de código retornam ao ambiente local; não há desenvolvimento permanente na VM.

## Fase 6 — GO / NO-GO (#227) — CONCLUÍDA

A decisão da #227 foi concluída e consumida pela promoção da PR #362.

A promoção arquitetural não altera automaticamente:

```text
ready_for_real_data=true
```

Qualquer mudança futura desse estado pertence ao contrato persistente e
auditável da #384.

## Fase 7 — enforcement arquitetural (#344) — CONCLUÍDA

Blocos concluídos e promovidos para `main`:

1. #345 Architecture Doctor — concluída e promovida pela PR #385;
2. #346 Agent Skills — concluída;
3. #347 Certification Proof — concluída pela PR #393;
4. #349 Deterministic Runtime — concluída pela PR #394;
5. #348 Authorization / Access Context — concluída pela PR #395;
6. #350 Reliable Async — concluída pela PR #396, com lease distribuído e
   decisão documentada de não introduzir outbox sem caso concreto.

As Issues #365 e #364 foram fechadas em 08/10/2026. Os upgrades de dependências
priorizados também foram integrados. A próxima fronteira é confirmar a correção
de segurança #408 com CodeQL, fechar o escopo residual da #83 em banco isolado,
concluir a correlação GOV-07 da #293 e então escolher uma única entrega de
produto.

## Fase 8 — certificação persistente para dados reais (#384) — CONCLUÍDA

Fundação já promovida pelas PRs #386 e #387:

- evento append-only persistido e migration dedicada;
- leitor DB-first e relatório composto;
- evidência versionada `real-data-promotion-evidence.v1`;
- plano determinístico, confirmação forte e executor transacional sob advisory
  lock PostgreSQL;
- CLI dry-run por padrão, com escrita condicionada a `--execute` e à confirmação
  exata emitida no dry-run.

Prova PostgreSQL isolada concluída em 06/10/2026: concorrência serializada,
idempotência, rejeição de stale plan e reconstrução após restart.

Conclusão operacional em 06/10/2026:

1. identidade canônica derivada de backup consistente `pre-prod-backup.v3`;
2. evidência própria `real-data-promotion-evidence.v1` aprovada;
3. evento `PROMOTE` persistido para a identidade exata do runtime no SHA
   `3ab054f61e34f440dddf93c170259958243d58af`;
4. `/ready=200` e `ready_for_real_data=true` reconstruídos pela autoridade
   DB-first, inclusive após restart.

Integração concluída em 06/10/2026: `/ready` resolve ambiente, branch, SHA,
dataset e revision Alembic independentemente do evento, consulta a decisão
persistida e falha fechado em qualquer ausência ou divergência. O bootstrap em
memória permanece apenas diagnóstico.

Qualquer mudança posterior de environment, branch, SHA, dataset ou revision
Alembic invalida essa correspondência e exige novo ciclo completo. O contrato
permanece fail-closed em qualquer ausência, revogação ou divergência.

O SHA `3ab054f61e34f440dddf93c170259958243d58af` acima é a identidade histórica
promovida em 06/10/2026. O checkout estável atual é
`b37661921e3a8455f45c8b676b28955d6ad3d0ea`, mas o working tree está modificado.
O runtime observado não corresponde à identidade certificada e `/ready` está
fechado. Não inferir certificação para o checkout atual sem um ciclo novo.

## Rebaseline de segurança e continuidade — 16/10/2026

- #408: sanitização em `stable-15jun` pela PR #413; regressões
  complementares integradas pela #419 com CI aprovada. A última execução do
  deep scan é anterior às correções; confirmação CodeQL continua pendente.
- #83: código estável já inclui download autenticado, reautenticação de restore,
  auditoria, status persistido e retenção. Falta um ciclo de integração em banco
  descartável; nenhum restore real foi executado.
- #293: GOV-07 continua pendente até concluir a revisão de Issues abertas e
  sincronizar os documentos vivos.
- Inventário GitHub: 23 Issues abertas, nenhuma PR aberta; ver
  `docs/ISSUE_GOVERNANCE.md` para agrupamento e sequência.
- Não há PRs abertas no inventário consultado. OCI/#284 permanece backlog.

## Dívidas financeiras não bloqueantes por padrão

### #149 — TWR diário Tesouro/Renda Fixa

- Tesouro: valuation DB-first, snapshots dedicados, calendário canônico e
  eventos monetários persistidos consumidos uma única vez no TWR;
- Renda Fixa: lifecycle, valuation e TWR dedicados, com oracles para aportes,
  resgates parciais, múltiplas aplicações e fronteiras de cobertura;
- cadeia temporal: lacunas de PU, benchmark ou calendário permanecem explícitas
  e não promovem retorno parcial como oficial;
- elegibilidade: regra oficial B3 item 95 encontrada — título disponível na
  conta de custódia na manhã do pagamento antes de depósitos/transferências;
- pendência factual: posição de custódia por conta/carteira nessa manhã e base
  tributável/IRRF por lote; CSV agregado não prova esses valores;
- certificação de runtime é gate separado para promoção a dados reais, não
  requisito de cada iteração de desenvolvimento da #149.

Não fabricar retorno nem evento monetário. Indisponibilidade e cobertura
incompleta devem continuar explícitas.

### Eventos corporativos

Eventos portfolio-scoped já podem ser coletados. No dataset alvo, a varredura de
materialidade de 22/09/2026 não deixou evento material em `UNRECONCILED`: AMOB3
ficou formalizada como 1 `MATCHED` canônico + 1 `CONFLICT` revisável, e KLBN11
ficou em `CONFLICT` até existir evidência documental de liquidação fracionária
para eventual `MATCHED`.

## Backlog funcional classificado

| Issue | Estado | Relação com primeiro GO |
|---|---|---|
| #58 detalhe global do ativo | implementada | consolidada na gaveta `AssetDetailDrawer.tsx` |
| #90 UX Patrimônio | planejada | pós-GO |
| #246 Metas + Análise | Metas operacional parcial; macroprojeto planejado | não blocker automático |
| #351 UI/UX V2 | implementada | entregue junto ao `AssetDetailDrawer.tsx` |
| #352 seleção de classe | fechado | validada manualmente; nao blocker |
| #353 scroll | bug UX P2 | não blocker automático |
| #354 senha | fechado | não blocker enquanto frontend/backend seguirem alinhados |
| #355 taxonomia RF | implementada | normalização fiscal e títulos unificados |
| #356 paginação | planejada | pós-GO |
| #357 export | planejada | pós-GO |
| #358 import B3 | planejada | pós-GO |
| #359 calculadoras | implementada | entregue em `/carteira/ferramentas/*` |
| #360 Analysis Engine | implementada | motor determinístico de análise |
| #361 IA | implementada | camada de síntese em linguagem natural (`AnalisePage.tsx`) |
| #97 OAuth | implementada | Google OAuth 2.0 e MFA TOTP (`20261022_auth_oauth_mfa`) |

## Estado por domínio

| Domínio | Estado |
|---|---|
| Core/Autenticação | 🟢 funcional com Google OAuth 2.0 e MFA TOTP (#97) |
| DB-first/provider boundary | 🟢 consolidado |
| Transações/lifecycle | 🟢 canônico |
| CSV | 🟢 certificado |
| Patrimônio/Resumo | 🟢 reconciliado |
| Snapshots/rebuild | 🟢 avançado/certificado |
| Tesouro | 🟢 valuation/TWR dedicados; ingestão factual de cupons/amortizações pendente na #149 |
| Renda Fixa atual | 🟢 lifecycle, valuation e TWR dedicados |
| RF TWR diário | 🟢 oracles canônicos; nova identidade runtime ainda exige certificação |
| Proventos `pre-prod-dividends-seed.v2` | 🟢 asset-based; direitos sob demanda; portfolio-scoped comprovado |
| Proventos gate amplo | 🟢 #226 portfolio-scoped suficiente |
| Eventos corporativos | 🟠 sem `UNRECONCILED` material; KLBN11 em `CONFLICT` revisável |
| IRPF suportado | 🟢 funcional |
| Metas operacional | 🟢 básico funcional |
| Análise/IA | 🟢 implementado (#360 / #361) |
| Detalhe de Ativo | 🟢 implementado (#58 / #351) |
| Calculadoras & Simulação | 🟢 implementado (#359) |
| Usuários assistidos | 🟢 GO_ASSISTED |
| Dados reais amplos | 🟢 GO somente para a identidade runtime certificada pela #384; fail-closed em qualquer divergência |

## Governança

- não abrir PR para cada microcommit;
- não misturar Dependabot/toolchain no SHA candidato sem necessidade;
- Issues e documentação são fonte viva e devem ser atualizadas junto das decisões;
- README, ROADMAP e CHANGELOG permanecem sincronizados;
- PR para `main` somente ao fechar um macrobloco estrutural certificado.

## Atualizacao factual — 17/10/2026

O runtime foi consultado no Docker: backend healthy, imagem rotulada com o SHA `5c4ad3906475316294196a826ff140cb3e4bf950`, `ENVIRONMENT=production`, branch `stable-15jun`, dataset `pre-prod-backup.v3:sha256:7d97c52de9ae58ad457f3ffe25055a9963a6a0dea4c9690b8dc72f900fa7133e`, Alembic `20261016_corp_ev_effective_date` e `/ready=200` (`ready_for_real_data=true`, evento 6 persistido). A certificacao vale somente para essa identidade.

O checkout/runtime estao em `5c4ad3906475316294196a826ff140cb3e4bf950`; `origin/stable-15jun` local permanece em `b37661921e3a8455f45c8b676b28955d6ad3d0ea` (tres commits atras). O SHA remoto vivo nao foi confirmado e nenhum push foi feito. Quatro itens `.tmp-candidate-*` preexistentes foram preservados.

Issues #83, #293 e #408 foram consultadas ao vivo e permanecem abertas. A prova recente de #83 cobre backup/restore por funcoes de servico e reconciliacao estrutural em banco descartavel, mas nao autentica/audita/consulta status via API administrativa. #408 aguarda confirmacao CodeQL posterior as correcoes. GOV-07/#293 aguarda correlacao final do inventario integral. Esses status prevalecem sobre fotografias anteriores neste documento; os registros historicos permanecem preservados.

Qualquer novo SHA implantado exige novo backup v3, restore, proof, gates e dry-run vinculados a identidade nova. A promocao anterior certifica apenas `5c4ad390`.
## Resultado GOV-07 — 17/10/2026

Consulta ao vivo encontrou 22 Issues abertas, sem PR aberta. A correlacao nao
identificou Issue claramente duplicada ou sem destino; #83 esta fechada, #353
ja tem implementacao e testes unitarios com validacao desktop/mobile restante,
e os outros residuos estao classificados em `docs/ISSUE_GOVERNANCE.md`. A
correlacao esta concluida para o snapshot local, mas #293 segue aberta enquanto
nao for possivel reconciliar/publicar o snapshot: o conector nao forneceu o SHA
da ponta `stable-15jun`, e a consulta Git falhou por rede. Nenhuma imagem ou
runtime foi alterado neste bloco.

## Atualizacao de execucao — 17/10/2026

A Issue #83 foi fechada como concluida apos backup, download autenticado e restore via API em ambiente PostgreSQL descartavel; o runbook e a evidencia estao registrados em `docs/ADMIN_BACKUP_RESTORE_REHEARSAL.md` e `artifacts/admin-backup-restore/20261017-issue83/`. Proximo bloco: confirmar CodeQL para #408; depois concluir GOV-07/#293. As etapas antigas que listavam #83 como pendente sao fotografias anteriores a esta execucao.


## Atualizacao #355 - validacao do bloco backend - 17/10/2026

A stack `sgi-usertest` foi reconstruida com backend e frontend. Migration
`20261017_fixed_income_contracts` aplicada automaticamente no alvo `head`
configurado somente na stack de testes. Os 18 testes focados passaram; teste
PostgreSQL transacional rejeitou FK cross-portfolio e confirmou rollback sem
linhas residuais. `/health=200`, API presente na OpenAPI e frontend em
`127.0.0.1:18080=200`. `/ready=503` segue esperado para identidade `testing`
sem dataset/certificacao reais. A interface ainda nao cadastra/associa contratos;
proximo passo funcional e integrar formulario de aplicacao/resgate com a API,
mais cenarios de edicao/importacao legado. Digests no runbook de testes.


## Atualizacao de execucao — Issue #355 — 17/10/2026

- **Concluido neste bloco:** formulario de transacoes integrado a API de contratos estruturados; criacao/associacao atomica e edicao com preservacao do vinculo e dos valores originais.
- **Compatibilidade:** contratos sao opcionais para lancamentos legados; CSV antigo continua funcionando sem associacao inferida. CSV estruturado (colunas explicitas de contrato e exportacao) permanece pendente.
- **Validacao:** 16 testes focados de frontend, typecheck e quatro testes backend passaram. `sgi-usertest` usa a migration `20261017_fixed_income_contracts`; backend/frontend saudaveis; `/ready=503` esperado para ambiente sintetico sem certificacao real.
- **Proximo bloco:** desenhar e implementar importacao/exportacao CSV com campos de contrato explicitos, preservando dry-run, validacao e compatibilidade do formato antigo.


## Atualizacao de execucao - CSV de Renda Fixa - 18/10/2026

- **Concluido:** template, importacao dry-run/atomica e exportacao de transacoes agora carregam metadados de contratos estruturados.
- **Agrupamento:** `fixed_income_contract_key` e local ao arquivo. Linhas com a mesma chave e metadados coerentes criam/reutilizam um contrato na carteira importada; IDs internos nao sao exportados.
- **Compatibilidade:** arquivo antigo com nove colunas permanece valido e nao cria contrato nem infere vinculo. Metadados de contrato fora de `RENDA_FIXA`, chaves sem metadados ou termos divergentes sao bloqueados no dry-run.
- **Validacao:** 82 testes backend, 7 testes frontend, typecheck e build Docker passaram. As imagens atuais estao aplicadas a `sgi-usertest`; `/ready=503` continua esperado para identidade sintetica. O primeiro build combinado retornou EOF apos a exportacao; o backend foi reconstruido em comando isolado e validado no runtime.
- **Proximo passo:** exercitar o fluxo visual com arquivo sintetico e conferir a experiencia de exportacao/download em desktop e mobile antes de fechar a Issue #355; nenhum CSV real esta autorizado por esta etapa.


## Atualizacao de execucao - Hierarquia do formulario RF - 18/10/2026

- **Concluido:** tipo de produto aparece antes do indexador na criacao de contrato de Renda Fixa.
- **Metadado fiscal:** produtos com tratamento usualmente isento sugerem `tax_exempt=true`; os demais iniciam como nao informado. A escolha manual e preservada ao trocar o produto. A sugestao nao calcula IRPF nem substitui conferencia documental.
- **Validacao:** 14 testes focados do modal, `npm run typecheck` e build Docker passaram. Frontend atualizado na stack isolada `sgi-usertest`; API `/health=200`, frontend `127.0.0.1:18080=200`; `/ready=503` esperado em testing sem certificacao real.
- **Proximo bloco:** validar visualmente os fluxos de cadastro e CSV com dados sinteticos, em desktop e mobile, sem inserir dados financeiros reais.


## Atualizacao de execucao - Agrupamento automatico RF e prefill Tesouro - 18/10/2026

- **Implementado no checkout:** reutilizacao de contrato com termos integralmente equivalentes na mesma carteira; o formulario deixa de mostrar a escolha de ID/registro. Atalho de Renda Fixa no resumo hidrata o contrato apenas quando existe uma correspondencia unica. Atalho do Tesouro passa vencimento conhecido e usa catalogo/cotacao persistida para os demais termos disponiveis.
- **Validacao:** typecheck passou. Build frontend compilou. Nao foram adicionados nem executados testes neste bloco.
- **Runtime:** BuildKit encerrou com EOF ao exportar a imagem backend; depois Docker Desktop informou falha de inicializacao WSL (`0xc00000fd`). Imagens e estado dos containers nao confirmados como aplicados.
- **Retomada:** recuperar Docker, auditar estado da stack `sgi-usertest`, concluir build/recreate e verificar as rotas antes da validacao visual. Dados/volumes da stack principal nao foram alvo.

### Recuperacao confirmada - 18/10/2026

Docker voltou sem reinicio do engine; rebuild e recreate backend/frontend concluidos. `/health=200`, frontend 200, migration `20261017_fixed_income_contracts (head)`, `/ready=503` esperado para testing sintético. Imagens em execucao e digests estao em `docs/USER_TEST_STACK.md`; dados e volumes preservados. Proximo bloco: validacao visual/funcional dos atalhos e agrupamento automatico usando somente dados sinteticos.

### Validacao automatica - agrupamento RF e prefill - 18/10/2026

- Teste backend de regressao adicionado: writer reusa contrato equivalente na mesma carteira e separa termos divergentes. Suite `test_fixed_income_contract_service.py`: 12 passaram (SQLite em memoria).
- Teste frontend de prefill foi adicionado; Vitest nao concluiu, mesmo apos elevacao, e foi interrompido sem resultado. `npx tsc --noEmit` passou.
- Browser integrado indisponivel (`agent.browsers.list()` vazio); fluxo desktop/mobile segue pendente de validacao visual em sessao de navegador.
- Imagem atualizada e aplicada em `sgi-usertest`; digests e estado abaixo em `docs/USER_TEST_STACK.md`. Backend healthy, `/health=200` dentro do container, frontend `127.0.0.1:18080=200`; `/ready=503` esperado para ambiente sintetico. DB, Redis e volumes preservados.
- Proximo passo: completar exercicio visual/funcional dos atalhos e criar/importar contratos somente com dados sinteticos quando houver browser disponivel.

### Escopo por carteira do agrupamento automatico - 18/10/2026

A regressao agora cobre isolamento entre carteiras: dois contratos equivalentes em carteiras distintas recebem IDs distintos. Suite backend do servico: 13 testes passaram em SQLite em memoria. A imagem backend foi atualizada no sgi-usertest; detalhes e identidade final em `docs/USER_TEST_STACK.md`. Continua pendente validacao visual por indisponibilidade do browser integrado e o teste Vitest do prefill nao concluiu.

Revisao da Issue #355 encontrou criterio remoto antigo de seletor explicito, enquanto a implementacao atual remove esse seletor e agrupa por equivalencia de termos dentro da carteira. A divergencia foi registrada para alinhamento no proximo bloco documental; nenhum estado remoto foi alterado.

O backend recomposto para este bloco esta em `sha256:700171073da7ac0fff016e3f64627f19dc0a72ff0aaf6ea90667c63d367e7708`; migration head confirmada, servicos saudaveis, zero transacoes/contratos no banco de teste e readiness 503 esperado. A validacao frontend/visual permanece pendente.

### Normalizacao da identidade textual de contrato - 18/10/2026

O schema agora colapsa espacos consecutivos em nome de exibicao e emissor; o writer compara a caixa do emissor como ja fazia para o nome. Isso evita contratos duplicados por variacao tipografica em campos textuais, mantendo os demais termos tipados exatos e o escopo da carteira. Os 13 testes focados passaram apos a mudanca. Imagem backend sera atualizada neste bloco; visual e Vitest seguem pendentes.

Digest backend final deste bloco: `sha256:93053a6fb003b46b84beaea359235033deb051f4cde3654904e436aaef1cba58`; frontend preservado em `sha256:7224856e167182dab7db87f49c69a92a2ba88bb1d4d445b5eace5666d8b57169`. Ambos refletem o estado de testes local, nao uma release certificada.

Correcao do registro anterior: a frase de que a imagem backend "sera atualizada" foi superada pela atualizacao concluida. Digest backend ativo: `sha256:93053a6fb003b46b84beaea359235033deb051f4cde3654904e436aaef1cba58`; verificacao final em `docs/USER_TEST_STACK.md`.

### Stack completa para testes assistidos - 18/10/2026

Backend e frontend atuais aplicados em `sgi-usertest`. Digests, identidade, checagens e limites em `docs/USER_TEST_STACK.md`. Frontend e bundle retornam 200, rotas de contratos de Renda Fixa e exportacao CSV estao registradas na especificacao de rotas, banco de dados e volumes permanecem preservados e sem transacoes/contratos/eventos de certificacao. Pronta para testes assistidos por usuarios; `/ready=503` e esperado e nao ha certificacao de dados reais. A verificacao visual do agente e Vitest de prefill seguem pendentes.


## Atualizacao de execucao - UX fiscal e carencia de Renda Fixa - 18/10/2026

- O tipo de produto determina `tax_exempt` tanto no frontend quanto no schema da API. CDB, RDB, LC, debenture comum, Letra Financeira e Outro seguem tabela regressiva. LCI, LCA, LIG, CRI, CRA e debenture incentivada sao classificados como isentos, condicionados aos requisitos legais da emissao e do titular.
- O nome do titulo passa a incluir o emissor; o campo separado foi removido. Contratos legados continuam preservados e o agrupamento considera o nome de exibicao informado.
- Liquidez diaria limpa vencimento/carencia; carencia fica oculta e o payload envia `grace_period_end=null`.
- O simulador #359 escolhe o tipo de cada titulo e deriva a aliquota sem perguntar ao usuario se o produto e isento.
- Testes: frontend 31/31; backend `test_fixed_income_contract_service.py` 20/20; `npm run typecheck` aprovado. Imagens atualizadas e publicadas em `sig-v2` no commit `8391474917684caa4e92f30d8b7c00cdb7ac5a28`; `/health=200`, rota/bundle publicos 200 e Alembic head. `/ready=503` continua associado a identidade de certificacao anterior; nenhum evento foi promovido. DB, Redis, volumes e Tunnel preservados.
- Limite: classificacao por tipo nao transmite a declaracao IRPF nem substitui informe financeiro; isencoes dependem do enquadramento legal. Validacao visual depende de browser conectado.

## Rebaseline de validacao - 18/10/2026

- A stack unica sig-v2 esta em execucao: backend, PostgreSQL e Redis healthy; Tunnel e frontend ativos; /health=200; Alembic esta em head.
- Eventos corporativos tem rotas e UI implementadas. Os testes focados passaram (backend 80/80, frontend 6/6). No banco, 125 eventos: 121 UNRECONCILED, 3 CONFLICT, 1 MATCHED canonico; tres conflitos incidem em datas de posicao de AMOB3/KLBN11 e sao excluidos da projecao. NIKE34 tem dois eventos B3 sem data efetiva. A coleta nao roda em job recorrente.
- A Issue #370 permanece aberta ate existir evidencia externa para KLBN11. Este e um limite factual dos dados: nao alterar fator/data nem autorizar liquidacao sem documento de custodia/corretora.
- /ready=503 por divergencia do evento persistido de certificacao em commit, dataset e revisao Alembic. Conforme decisao do usuario, esse estado nao e tratado como gate para desenvolvimento e testes assistidos; nenhum evento de certificacao foi promovido neste bloco.
- Proximo bloco: triagem individual de eventos corporativos por autoridade e tipo, seguida de smoke autenticado de Proventos, IRPF e lifecycle. Nenhuma sincronizacao ampla de provider foi executada nesta rodada.
## Rebaseline de eventos globais - 18/10/2026

UNRECONCILED descreve estado de reconciliacao; nao significa falta de asset_id ou fato falso. Na fotografia de 18/10, havia 121 registros: 120 globais e uma troca de ticker especifica de carteira. O evento NIKE34 164 foi reconciliado depois dessa fotografia; o estado corrente esta descrito na auditoria B3 abaixo. Os 118 eventos BRAPI/Yahoo continuam fora da projecao; ha 10 pares com datas divergentes de 1-3 dias. Os conflitos AMOB3/KLBN11 permanecem materiais.

Proximo bloco: definir elegibilidade canonica por autoridade e cobertura do provedor, manter B3 como primaria, BRAPI como complemento limitado e Yahoo como fallback explicito. Validar que um unico fato canonico se projeta em cada carteira elegivel sem duplicar eventos nem mutar o ledger. Nao promover linhas em lote nem inferir datas.

## Auditoria B3 e bloqueio de seed - 18/10/2026

Consulta B3 cobriu 21 tickers; o normalizador filtra ISIN, converte percentuais e rejeita tipos desconhecidos. Eventos NIKE34 165 e 164 estao MATCHED, com datas efetivas 13/10/2026 e 09/02/2021, respectivamente; a fracao 0,2 do evento 165 continua pendente, sem caixa inventado. Para o evento 164, fator/ratio foram corrigidos de 900 para 10 sob backup v3, e nao havia posicao elegivel na data. Revisao read-only: 119 `UNRECONCILED` globais mais uma troca portfolio-scoped, 3 `CONFLICT` e 3 `MATCHED`. Permanecem cinco labels BRAPI nao-quantitativos, fatores extremos, 10 pares de datas divergentes e seis eventos de quantidade B3 sem linha correspondente, alem das subscricoes que nao aumentam quantidade automaticamente. Imagem backend atualizada e documentada em `CORPORATE_ACTIONS.md`. Proximo: triagem individual dessas categorias; nenhuma promocao em lote.

## Contrato para eventos complexos - 19/10/2026

Mapeamento de incorporacao, cisao e resgate em `docs/CORPORATE_EVENT_COMPLEX_ACTIONS_DESIGN.md`. DTO/enum neutro e classificador candidato B3 foram implementados; a saída fica explicitamente não projetável e sem fator/data efetiva. O modelo ainda não tem pernas multiativo nem projetor de conversão/caixa. `ticker_change_processor` é portfolio-scoped e cria transações sintéticas no fluxo CSV, portanto não é reutilizado. Nenhum evento real foi alterado. Próximo bloco: modelar pernas de destino/alocação de custo e projetor puro não monetário; resgates em dinheiro ficam separados. Os cinco registros BRAPI mal tipados permanecem fora da projeção.

Deploy no ambiente de testes: backend da imagem unica atualizado para `2e8b36bdb0cd4d534c4b61b58fa06d7f64e43754` (`sha256:4e129ab9b32319c193ee9655cd43432b4bd400288f4c734fc504c0e377134cb7`). `/health=200`, `/ready=503`; nenhum dado financeiro ou certificacao foi alterado.


## Eventos corporativos complexos - 19/10/2026

O motor recebeu contrato em memoria para pernas destino e projetor puro para incorporacoes/cisoes sem caixa. Fatores de conversao e alocacoes de custo sao explicitos; o custo total precisa ser conservado. Nao ha persistencia multi-perna nem integracao com posicoes/snapshots; nenhum evento ou dado financeiro foi aplicado. Proximo bloco: definir persistencia e vincular evidencias/reconciliacao antes de integrar os leitores.


## Persistencia de eventos corporativos multi-perna - 19/10/2026

Decidida estrutura aditiva: campos de fator/alocacao residual no evento pai e linhas filhas por ISIN destino, com fator, alocacao e evidencia por perna. Validacao de soma e elegibilidade fica no servico de dominio; eventos incompletos seguem fora da projecao. Nenhum backfill/DDL foi executado. Modelo e migration implementados; backup v3 e restore isolado reconciliado (`ok=true`). Proximo: validar upgrade/downgrade no clone e depois aplicar a revisao aditiva ao runtime preservando o backup. #272 permanece separada; #370 segue limitada a evidencia KLBN11.


### Persistencia multi-perna publicada - 19/10/2026

Migration aditiva `20261019_corp_event_legs` aplicada apos restore reconciliado
e teste upgrade/downgrade/upgrade em clone descartavel. A tabela destino foi
criada vazia; 125 eventos corporativos e 425 transacoes permaneceram iguais.
Imagem unica de testes: runtime commit `f03bb5555db71c8c3ffad16e1955ebef3fb4a62e`,
digest `sha256:ad89f1e0e7644809b93ded1dc7ee927689dbba8d9b9114b311d74081cd275f4d`.
Proximo bloco: persistencia atomica e idempotente das resolucoes com evidencia,
validacao origem+destinos e gate fail-closed antes de integrar ao projetor.


### Separar lancamentos CRIPTO da cobertura de historico - 19/10/2026

Corrigido o acoplamento que recusava compras/vendas e CSV quando a cauda de
precos tinha `HISTORY_END_UNAVAILABLE`, apesar de o ativo e o preco da operacao
serem informados e o ativo existir no catalogo. Historico incompleto permanece
fail-explicit para valuation/readiness. Busca de catalogo tambem inclui ativos
persistidos sem lifecycle de historico certificado e exclui fixtures sinteticas.
Validacao focada: 82 testes passaram. Publicado na imagem unica do backend no
commit `a32b5885f939c236b7e97fecaec4fbbc3209d005`, digest
`sha256:47a7c0b0d5e602c5f8572ead9a4b11b23ee08ff0f023435d60c40c56a885e42f`.
Runtime read-only confirmou BTC no catalogo, busca e preflight CSV sem erros;
`/health=200`, servicos saudaveis. Proximo: obter relatorio do dry-run/amostra
anonimizada para falhas CSV de outros tipos de ativo.

Atualizacao do proximo bloco #370 (19/10/2026): integrar a projecao multiativo coordenadamente em posicoes, custo/realizado, snapshots/TWR, resumo e IRPF. Eventos incompletos seguem fora da projecao e KLBN11 aguarda evidencia externa. O contrato de integracao e a divergencia de runtime estao registrados em docs/CORPORATE_EVENT_COMPLEX_ACTIONS_DESIGN.md.


## Otimização de Performance de Queries e Governança de Índices - 14/11/2026

Auditoria abrangente e implementação de otimizações de I/O e consultas SQL:
1. **Eliminação de N+1:** Resolução em lote (`IN (...)`) de nomes de ativos em `performance_service.py` eliminando queries individuais por posição em loop.
2. **Unificação de Metadados de Ativos:** Fusão das leituras de logotipos e nomes em um único round-trip (`_fetch_asset_metadata_batch`) em `portfolio_service.py`.
3. **Desduplicação de Proventos Canônicos:** Reutilização dos proventos já calculados nas posições em `canonical_positions_service.py`, evitando execução redundante do pipeline de direitos na rota `/positions`.
4. **Governança de Índices Alembic (`20261114_perf_query_indexes`):** Adição dos índices compostos e funcionais `idx_txn_portfolio_ticker` em `transactions (portfolio_id, ticker)` e `idx_assets_lower_ticker` em `assets (lower(ticker))`.
5. **Carga Temporal de Snapshots:** Limitação da janela de snapshots diários a 366 dias em `rentabilidade_kpi_service.py` com fallback resiliente para carteiras inativas, eliminando a carga desnecessária de séries inteiras de múltiplos anos em memória.
6. **Leitura Condicional de Metadados de Posições Encerradas:** Em `rentabilidade_asset_result_service.py`, a consulta de transações para custo inicial passa a ser executada apenas quando existem ativos encerrados (`closed_tickers`), e restrita estritamente a esses tickers via `IN (...)`.
7. **Bulk Upsert de Metas de Alocação:** Em `class_target_service.py`, o método `bulk_upsert_targets` foi unificado em uma única instrução atômica `INSERT ... ON CONFLICT DO UPDATE` via PostgreSQL `pg_insert`, substituindo upserts individuais em laço.
8. **Bulk Upsert de Snapshots por Classe:** Em `portfolio_class_snapshot_service.py`, substituição de instruções `INSERT ... ON CONFLICT DO UPDATE` individuais executadas dia a dia por classe por buffer em lote (`_upsert_class_snapshots_batch`) processando até 100 registros por instrução nativa, reduzindo round-trips SQL em ~98% durante rebuilds históricos.
9. **Eliminação de N+1 no Loop Diário de TWR (`has_partial_prices_silent`):** Em `silent_price_coverage_service.py` e `portfolio_snapshot_canonical_twr_service.py`, adição de cache de resolução `ticker_to_asset_id` e primeira data de cotação histórica (`first_dates_cache`), evitando centenas de consultas repetidas na tabela `assets` e `asset_prices` ao longo dos dias do rebuild.
10. **Coalescência de Transações e PnL Realizado em `/summary`:** Em `portfolio_summary_service.py`, `portfolio_service.py` (`calc_raw_positions`) e `realized_pnl_projection_reader.py` (`load_realized_pnl_by_ticker`), as transações da carteira passam a ser carregadas uma única vez e compartilhadas entre a valoração intradiária de posições e o cálculo de resultado realizado, eliminando consultas redundantes em `Transaction` a cada chamada de resumo de carteira.
11. **Bulk Upsert de Snapshots TWR Consolidados:** Em `portfolio_snapshot_twr_components.py` e `portfolio_snapshot_canonical_twr_service.py`, substituição de instruções `INSERT ... ON CONFLICT DO UPDATE` individuais executadas dia a dia da carteira por buffer em lote (`upsert_enriched_snapshots_batch`) processando em blocos de até 100 snapshots por instrução nativa no rebuild histórico (~18 execuções em vez de 1.800 em 5 anos), com fallback transparente e compatibilidade retroativa para mocks de teste.
12. **Coalescência de Transações na Valoração de Renda Fixa em `/summary`:** Em `fixed_income_valuation_service.py` e `portfolio_summary_service.py`, suporte a recebimento de `transactions` pré-carregadas nos métodos de valoração de títulos de renda fixa (`get_fixed_income_valuations`, etc.), eliminando consulta separada de transações ao carregar a posição patrimonial consolidada.
13. **Alinhamento Funcional com `idx_assets_lower_ticker` e Remoção de Funções Inibidoras de Índice:** Em `lifecycle_aware_price_service.py` e `routers/assets.py`, alinhamento do filtro de ticker para `func.lower(Asset.ticker).in_(tickers_lower)`, e em `transaction_service.py` e `routers/transactions.py`, remoção de `func.upper(Transaction.asset_type)` em benefício de comparação direta indexável `Transaction.asset_type == at`.
14. **Governança de Foreign Keys Não Indexadas:** Expansão da migration `20261114_perf_query_indexes` e modelos declarativos para indexar FKs ausentes: `ix_portfolio_positions_asset_id` em `portfolio_positions (asset_id)`, `ix_corporate_events_portfolio_id` em `corporate_events (portfolio_id)` e `ix_corp_event_destination_leg_event` em `corporate_event_destination_legs (corporate_event_id)`, acelerando joins e cascading checks.
15. **Higiene de Rotas, Determinismo Temporal e Resiliência (Onda 4):** Eliminação da rota duplicada `/api/v1/irpf/{portfolio_id}/irpf` no FastAPI (`main.py`) unificando a superfície canônica em `/api/v1/portfolios/{portfolio_id}/irpf`, atualização do smoke test operacional (`test_ready_http_smoke.py`), saneamento de `datetime.utcnow()` obsoleto no Python 3.12 em `ticker_change_processor.py`, injeção canônica de `Clock` em `goals_service.py`, configuração de loop scope explícito no `pytest.ini`, eliminação de avisos assíncronos no Vitest (`AddTransactionModal.test.tsx`) e calibração de `gcTime` e `refetchOnWindowFocus` no TanStack Query v5.


## Rebaseline de Segurança Frontend - 01/12/2026

Atualização do runtime frontend para `nginx:1.30.8-alpine` (`frontend/Dockerfile`) para mitigar o alerta Trivy MEDIUM #445 (`CVE-2026-132779`) e consolidação dos PRs Dependabot #609 (`eslint ^10.16.0`) e #612 (`cross-spawn 7.1.2`, corrigindo o alerta Dependabot CRITICAL #96 / `CVE-2026-137199`), mantendo 0 vulnerabilidades no `npm audit` e os pisos de segurança Alpine (`libexpat`, `pcre2`).

## Rebaseline de Segurança e Dependências - 30/11/2026

Consolidação direta em `stable-15jun` dos PRs Dependabot #599-#608 (`httpx 0.29.0`, `redis 8.2.0`, `pypdf >=7.2.0`, `email-validator 2.4.0`, `reportlab 5.1.2`, `react-router-dom ^7.18.7`, `@types/react ^19.3.3`, `@tanstack/react-query ^5.108.4`, `recharts ^3.11.1`, `vite ^8.4.0`, `autoprefixer ^10.7.0`, `postcss ^8.5.33` e `typescript-eslint ^8.74.0`) e renovação do layer Debian no `backend/Dockerfile` (`ARG SECURITY_REFRESH=2026-11-30`) para correção dos alertas Trivy #442 (`libzstd1` HIGH / `CVE-2026-124851`) e #443-#444 (`login.defs`/`passwd` / `CVE-2026-135901`). Os alertas permanecem abertos até nova varredura do SHA publicado em `main`.

## Rebaseline de Segurança e Dependências - 24/11/2026

Consolidação direta em `stable-15jun` dos PRs Dependabot #584, #585, #588 e #590-#596, correção do gate Flake8, atualização do runtime frontend para `nginx:1.30.7-alpine` e renovação do layer Debian backend sem o cliente PostgreSQL 17 redundante. A revisão acumulada também preserva `applied_at` como UTC naive conforme o contrato PostgreSQL e deduplica metas de classe normalizadas com semântica last-value-wins antes do upsert em lote. O bloco só pode seguir para `main` após suíte completa, build das imagens, auditorias de dependências e nova análise CodeQL/Trivy do SHA exato. Alertas históricos permanecem abertos até o scanner confirmar a correção.

## Evolução Patrimonial com Períodos Diários no Dashboard Resumo - 23/11/2026

Extensão do gráfico de Evolução Patrimonial no dashboard Resumo (`ResumePage`) para suportar séries temporais diárias:
1. **Períodos Diários Dedicados:** Adição das opções `Últimos 7 dias`, `Últimos 15 dias` e `Últimos 30 dias` no seletor de período, mantendo as opções mensais preexistentes (`6m`, `12m`, `24m`, `all`).
2. **Desacoplamento e Roteamento de Hooks:** Roteamento dinâmico em `ResumePage` para consumir `useDailyEvolution` e `useClassDailyEvolution` nos períodos diários, e `useMonthlyEvolution` e `useClassMonthlyEvolution` nos períodos mensais, com tipagem canônica e helper `isDailyPeriod`.
3. **Formatação de Eixo e Tooltip no `PatrimonioBarChart`:** Adaptação da propriedade `granularity?: 'daily' | 'monthly'`, permitindo rotulação no formato `DD/MM` nos pontos diários (evitando duplicidades de rótulo no mesmo mês) e apresentação da data completa no tooltip com identificação explícita de snapshot diário ou intradiário em tempo real.
4. **Cobertura de Testes e Tipagem:** Testes unitários atualizados em `useEvolution.test.tsx`, `useEvolution.test.ts`, `PatrimonioBarChart.test.tsx` e `ResumePage.test.tsx` (100% aprovados).
