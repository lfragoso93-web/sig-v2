# Contrato proposto para eventos corporativos complexos

Data: 19/10/2026  
Status: classificador/projetor e migration aditiva implementados; validacao isolada concluida, aplicacao no banco e integracao financeira pendentes.

## Contexto verificado

O motor atual normaliza desdobramento, grupamento, bonificaÃ§Ã£o e subscriÃ§Ã£o.
O projetor canÃ´nico aplica fatores de quantidade e preserva custo total nos
eventos suportados. Ele nÃ£o implementa transformaÃ§Ã£o de ativos de destino nem
liquidaÃ§Ã£o monetÃ¡ria de resgate.

O primeiro bloco tÃ©cnico acrescentou `ComplexCorporateActionKind`,
`B3ComplexCorporateActionCandidate` e
`normalize_b3_complex_corporate_action_candidates()` em
`corporate_action_engine.py`. O classificador identifica incorporaÃ§Ã£o, cisÃ£o e
resgate conhecidos da B3, exige ticker/ISIN de origem e data de direito e
agrupa vÃ¡rias linhas de ativo emitido para a mesma aÃ§Ã£o. Para incorporaÃ§Ã£o/cisÃ£o
exige ao menos um ISIN de destino. O DTO sempre declara `projectable=false`,
`quantity_factor=None` e `effective_date=None`; nÃ£o estÃ¡ ligado Ã  persistÃªncia,
ao leitor nem ao projetor.

`corporate_events` jÃ¡ contÃ©m `destination_asset_id`, `destination_ticker`,
`destination_isin_code`, `quantity_factor`, `destination_cost_allocation`,
`cash_component`, `record_date` e `effective_date`. Esses campos nÃ£o constituem
por si sÃ³ uma regra de domÃ­nio: hÃ¡ apenas um destino e o projetor nÃ£o os usa
para aplicar incorporaÃ§Ã£o/cisÃ£o/resgate.

O fluxo `ticker_change_processor` Ã© outro contrato: resolve uma mudanÃ§a de
sÃ­mbolo durante importaÃ§Ã£o CSV e pode acrescentar venda/compra sintÃ©ticas Ã 
tabela `transactions`. Ele Ã© portfolio-scoped e nÃ£o Ã© um processador global de
evento do emissor. NÃ£o deve ser chamado automaticamente para incorporaÃ§Ã£o ou
cisÃ£o.

## Tipos e requisitos factuais

| Classe econÃ´mica | Efeito a modelar | EvidÃªncia mÃ­nima antes de projetar |
|---|---|---|
| IncorporaÃ§Ã£o/troca de ativo | extingue origem e entrega um ou mais ativos destino | ISIN da origem e de cada destino, relaÃ§Ã£o de conversÃ£o, data efetiva e documento do emissor/B3 |
| CisÃ£o com entrega de ativo | mantÃ©m ou reduz origem e entrega um ou mais ativos destino | ISINs, quantidades/relaÃ§Ãµes por destino, alocaÃ§Ã£o de custo total e data efetiva |
| Resgate total em dinheiro | extingue quantidade e reconhece fluxo monetÃ¡rio/realizaÃ§Ã£o | quantidade elegÃ­vel, valor bruto por unidade ou montante oficial, data de pagamento, custos e tratamento fiscal aplicÃ¡vel |
| Resgate parcial em dinheiro | reduz quantidade e reconhece fluxo monetÃ¡rio/realizaÃ§Ã£o | todos os itens anteriores, mais quantidade ou proporÃ§Ã£o resgatada |

Labels como `INCORPORACAO`, `CIS RED CAP` ou `RESG TOTAL RV` nÃ£o definem
sozinhos o fator de conversÃ£o, ativo destino, preÃ§o de resgate ou alocaÃ§Ã£o de
custo. O nÃºmero `100` desses cinco registros BRAPI auditados nÃ£o Ã© um
multiplicador utilizÃ¡vel.

## Contrato de persistÃªncia proposto

1. Preservar cada fato de origem com `source_provider`, identidade e payload/hash.
2. Manter a aÃ§Ã£o global ligada ao ativo de origem (`portfolio_id=NULL`).
3. Representar cada destino como uma perna tipada, identificada por asset/ISIN,
   relaÃ§Ã£o de conversÃ£o e parcela de custo. Um Ãºnico campo de destino nÃ£o cobre
   cisÃµes com mais de um beneficiÃ¡rio; preferir tabela de pernas em vez de
   sobrecarregar `raw_metadata` ou criar vÃ¡rias aÃ§Ãµes economicamente duplicadas.
4. Validar `effective_date` separadamente do anÃºncio, deliberaÃ§Ã£o, record date,
   ex-date e Ãºltimo dia com direito.
5. Para transformaÃ§Ã£o sem caixa, exigir que a soma das alocaÃ§Ãµes de custo das
   pernas de destino e da origem residual preserve 100% do custo anterior.
6. Para dinheiro, persistir valor e tratamento somente com evidÃªncia explÃ­cita;
   projetar caixa/realizaÃ§Ã£o pelo contrato financeiro canÃ´nico, sem criar valor
   a partir de fator percentual nem alterar transaÃ§Ãµes histÃ³ricas.
7. Reconciliar e executar dry-run por evento. Eventos sem todos os campos ficam
   `UNRECONCILED`/fora da projeÃ§Ã£o; conflito factual fica `CONFLICT`.

## ProjeÃ§Ã£o e invariantes

- A posiÃ§Ã£o antes da data efetiva Ã© calculada somente pelo ledger persistido.
- O evento transforma a posiÃ§Ã£o em cada carteira elegÃ­vel; nÃ£o cria uma
  transaÃ§Ã£o histÃ³rica para fingir que a operaÃ§Ã£o foi feita pelo usuÃ¡rio.
- A quantidade final deve seguir a relaÃ§Ã£o oficial por perna e a polÃ­tica
  explÃ­cita para fraÃ§Ãµes.
- Em transformaÃ§Ãµes nÃ£o monetÃ¡rias, custo total deve ser conservado e repartido
  por alocaÃ§Ã£o documentada; nÃ£o inferir preÃ§o mÃ©dio de mercado para preencher
  custo.
- Resgate monetÃ¡rio permanece nÃ£o projetÃ¡vel atÃ© haver quantidade e valor
  oficiais conciliados e um contrato definido para fluxo e resultado realizado.
- Snapshots/cache sÃ£o invalidados e reconstruÃ­dos somente apÃ³s reconciliaÃ§Ã£o
  validada, backup e preflight das carteiras impactadas.

## SequÃªncia de implementaÃ§Ã£o

1. DTO/enum e classificador candidato B3: concluÃ­do. O classificador falha
   fechado para classe/data/destino ausentes, mas ainda nÃ£o demonstra relaÃ§Ã£o de
   conversÃ£o nem autoriza projeÃ§Ã£o.
2. Modelo e migration aditiva implementados. O evento pai registra fator e
   alocacao residuais da origem; cada destino fica numa linha filha identificada
   por ISIN, com fator, alocacao e referencia de evidencia proprios. A migration
   foi validada em clone restaurado; a aplicacao no banco operacional aguarda
   confirmacao final do runtime e do backup.
3. Projetor puro nao monetario: concluido para incorporacoes e cisoes. Recebe
   somente conversoes ja resolvidas, valida ISINs, fatores e conservacao do
   custo, e devolve origem residual e destinos sem precos de mercado. Nao le
   payload de provedor, nao reconcilia candidatos e nao grava ledger/banco.
4. Integrar leitor, posiÃ§Ãµes, custo, realizaÃ§Ãµes, snapshots, resumo e IRPF,
   mantendo desconhecidos fora da projeÃ§Ã£o.
5. Tratar resgates monetÃ¡rios em bloco separado, apÃ³s definir a fronteira entre
   fluxo de caixa, transaÃ§Ãµes e resultado realizado.
6. Validar com fixtures oficiais sanitizadas e casos de uma/mais carteiras,
   execuÃ§Ã£o idempotente, fraÃ§Ãµes e restart; sÃ³ entÃ£o planejar promoÃ§Ã£o de
   eventos reais por identidade e data.

## Fora do escopo deste desenho

- NÃ£o reclassifica nem reconcilia IDs 6, 19, 64, 97 ou 111.
- NÃ£o modifica `transactions`, posiÃ§Ãµes, snapshots ou eventos no banco.
- NÃ£o muda o comportamento de `ticker_change_processor`.
- NÃ£o autoriza coleta ampla, seed, migration, reconstruÃ§Ã£o ou alteraÃ§Ã£o da imagem.


## Publicação no ambiente de testes - 19/10/2026

O código foi publicado no commit `2e8b36bdb0cd4d534c4b61b58fa06d7f64e43754` e imagem `sha256:4e129ab9b32319c193ee9655cd43432b4bd400288f4c734fc504c0e377134cb7`. Apenas o serviço backend foi recriado. O import do DTO e classificador foi confirmado no container; `/health=200`, PostgreSQL e Redis OK, Alembic `20261017_fixed_income_contracts (head)`. Frontend e cloudflared permaneceram ativos. `/ready=503`; nenhuma certificacao foi criada e nenhum dado financeiro foi escrito. Nenhum teste foi executado neste bloco.

## Projetor puro de pernas nao monetarias - 19/10/2026

`corporate_action_engine.py` agora contem `CorporateActionDestinationLeg`,
`ResolvedNonCashCorporateAction`, `NonCashCorporateActionProjection` e
`project_non_cash_corporate_action()`. Cada destino exige ISIN, fator quantitativo
explicito e parcela de custo; a origem recebe fator residual e parcela propria.
As parcelas devem somar exatamente 1. Incorporacao extingue quantidade e custo
da origem; cisao permite origem residual. O custo anterior e conservado sem
inferencia de preco de mercado.

O projetor rejeita resgates monetarios, campos incompletos, destinos duplicados
ou iguais a origem, alocacao invalida e fatores nao positivos nos destinos.
Candidatos B3 nao se tornam projetaveis automaticamente. O projetor nao consulta
nem modifica `corporate_events` ou `transactions` e nao integra posicoes ou
snapshots. Persistencia multi-perna, evidencia/reconciliacao e fracoes continuam
pendentes. Compilacao e `git diff --check` passaram; testes nao foram executados.

## Modelo de persistencia multi-perna - 19/10/2026

### Estrutura aditiva proposta

- Manter `corporate_events` como evento pai global e identidade canonica do
  fato. Acrescentar `source_quantity_factor` e `source_cost_allocation`, ambos
  nulos enquanto o evento nao tiver conversao resolvida. Quando preenchidos,
  ambos sao obrigatorios em conjunto; o fator e nao negativo e a alocacao fica
  entre zero e um. Incorporacao exige ambos iguais a zero.
- Criar `corporate_event_destination_legs`, com FK para o evento pai e exclusao
  em cascata da linha filha. Cada linha contem `destination_isin_code` obrigatorio,
  `destination_asset_id` opcional ate a resolucao no catalogo, com `ON DELETE SET NULL` para preservar o ISIN, ticker informativo,
  `quantity_factor` positivo, `cost_allocation` entre zero e um e uma
  `evidence_reference` para a relacao/custo daquela perna.
- Garantir unicidade de ISIN de destino por evento e indice por evento. Uma
  repeticao de ingestao atualiza/ignora pela mesma identidade, sem criar perna
  duplicada. A ordenacao de leitura e pelo ISIN, sem depender da ordem do provider.
- Preservar as colunas legadas de destino no pai durante esta transicao; nao
  espelha-las nem usa-las como fonte das novas pernas. #272 governa qualquer
  retirada futura de aliases e segue separada desta migration.

### Gate de resolucao e projecao

Nao usar trigger cross-table para somar alocacoes. O servico de dominio valida
em uma transacao consistente que a alocacao da origem mais a soma das pernas e
exatamente 1, que ha ao menos um destino, que todos os ISINs/ativos estao
resolvidos e que cada referencia de evidencia esta presente. A acao so pode
chegar ao projetor quando estiver `MATCHED`, canonica, sem revisao, com
`effective_date`, evidencia de reconciliacao compativel, sem componente em
caixa e sem conflito. A falta de qualquer campo conserva o evento fora da
projecao. A politica de fracao continua obrigatoria antes de materializar
posicoes.

A migration e aditiva, sem backfill automatico dos campos de destino legados.
Nao altera `transactions`, snapshots, ativos ou status de reconciliacao. O DDL
foi validado em clone descartavel antes da aplicacao ao ambiente; a evidencia
esta registrada abaixo.

## Migration aditiva implementada - 19/10/2026

`CorporateEvent` ganhou `source_quantity_factor` e `source_cost_allocation`
com checks de par, sinal e faixa. O modelo novo
`CorporateEventDestinationLeg` mapeia `corporate_event_destination_legs`, com
identidade unica por evento/ISIN, ISIN de 12 caracteres normalizado, fator
positivo, alocacao de zero a um, referencia de evidencia obrigatoria, FKs para
evento/ativo e cascade do pai. A migration `20261019_corp_event_legs` e
aditiva; downgrade recusa quando houver dados resolvidos. O alvo default do
entrypoint aponta para essa revision. Nenhum backfill foi escrito no codigo.

O backup v3 do estado anterior foi gerado no run `20261019-094105`, commit
`bd62ff58f81843fb76899eb5c6ba1569b2ef5f8e`, PostgreSQL 16 consistente,
41.091.595 bytes, SHA-256
`d3184896487a4929ef679c79cf44c96354b1aca0b0202f23f03ac16aa5093580`. Restore
isolado reconciliou com `ok=true`: migrations iguais em
`20261017_fixed_income_contracts`, sem tabelas, contagens ou findings divergentes.
O DDL compilou em modo offline. Este paragrafo descreve o estado antes do
deploy controlado registrado abaixo; `/ready` e a certificacao permanecem
fora do gate de desenvolvimento.


## Aplicacao controlada no ambiente de testes - 19/10/2026

A migration foi validada no clone restaurado `sgi_restore_20261019_094105`:
upgrade para `20261019_corp_event_legs`, downgrade em clone vazio e novo
upgrade passaram; tabela presente no head e ausente apos downgrade. Relatorio:
`artifacts/pre-prod-rebuild/20261019-094105/corporate-event-legs-migration-validation.json`.
Apos essa validacao, o alvo do ambiente foi alinhado para a nova revision e
aplicado no backend existente. Sem backfill; a tabela filha inicia vazia, sem
mutacao de eventos, ledger ou snapshots. Backup pre-DDL: run
`20261019-094105`, SHA-256
`d3184896487a4929ef679c79cf44c96354b1aca0b0202f23f03ac16aa5093580`.
`/health=200`. `/ready=503` permanece esperado, pois a certificacao foi
removida como gate de desenvolvimento.


## Fronteira para integracao financeira - 19/10/2026

A persistencia e o projetor puro ainda nao alimentam as leituras financeiras. O leitor atual agrega uma timeline por ticker, enquanto uma cisao pode criar posicoes em varios ativos. A integracao deve ocorrer no contrato compartilhado de projecao para manter Resumo, custo, realizado, snapshots/TWR e IRPF consistentes.

Gate de carregamento: exigir evento global, MATCHED, canonico, sem revisao, com effective_date e evidencia MATCHED compativel; resolver origem e destinos pelo ISIN unico; validar asset_id contra o ISIN; exigir pernas, fatores positivos, referencias de evidencia, soma exata das alocacoes igual a 1, sem caixa e tipo incorporacao/cisao. Aplicar politica de fracao por carteira; qualquer ausencia ou divergencia mantem evento fora da projecao.

A saida compartilhada precisa representar saldos por identidade de ativo (asset/ISIN/ticker), quantidade, custo BRL e moeda original, eventos aplicados e fracoes pendentes. Incorporacao encerra a origem; cisao conserva a parcela residual e cria cada destino. Compra/venda posterior intercala pela data efetiva sem alterar transactions.

Sequencia: (1) resolver asset por ISIN de modo unico; (2) generalizar o projetor temporal para saida multiativo e movimentos intercalados, conservando custos; (3) migrar em conjunto posicao, custo/PM, realizado, snapshots/TWR, lifecycle, resumo e IRPF, sem descartar destinos em adaptadores ticker-only; (4) manter resgate monetario separado ate contrato de caixa/realizacao/tributacao; (5) validar em isolamento antes de qualquer dry-run por carteira. Nenhum snapshot ou runtime deve ser rebuildado nesta integracao.

Runtime observado em modo read-only em 19/10/2026: branch stable-15jun, commit a32b5885f939c236b7e97fecaec4fbbc3209d005, ambiente production, Alembic 20261019_corp_event_legs (head), /health=200, /ready=503 e certified_for_real_data=false. Checkout local a517e8871e42142cc77943d08f59bcc0d3a6946e. A divergencia de SHA impediu rebuild, migration, deploy e escrita financeira.

## Direitos por bonificacao e avisos de eventos - 19/10/2026

Direitos financeiros de bonificacoes com fracoes devem ser derivados por carteira a partir da posicao de transactions na record_date; nao exigir comprovante de credito individual nem criar transacao historica. Para KLBN11, usar a composicao oficial da Unit (1 ON + 4 PN) e a bonificacao de 1% por especie. As fracoes remanescentes foram leiloadas e o produto liquido fica disponivel proporcionalmente aos titulares em 24/02/2026. O comunicado informa venda de 79.949 ON a R$ 3,942352337 e 156.296 PN a R$ 3,942611212. Separar quantidades ON/PN antes de converter o provento proporcional e manter a precisao publicada ate uma regra de arredondamento final, documentada e aplicada uma unica vez.

Fontes oficiais: https://ri.klabin.com.br/para-o-investidor/perguntas-frequentes/, https://api.mziq.com/mzfilemanager/v2/d/1c41fa99-ac6c-e90c-c8d4-e59fbf62ad6f?origin=1 e https://api.mziq.com/mzfilemanager/v2/d/1c41fa99-efe7-4e72-81dd-5b571f5aa376/4c7d2a8f-0e01-a99f-c100-6f7e2737a216?origin=2.

A aplicacao deve informar o usuario em modal sobre cada evento corporativo futuro confirmado associado a ativo com posicao atual na carteira selecionada. Exibir ticker, tipo, data efetiva e descricao oficial disponivel. A dispensa vale pela sessao do usuario e por evento. A consulta e restrita por autorizacao da carteira e inclui somente evento global reconciliado como MATCHED, canonico, sem revisao e nao ignorado; conflitos e cadastros incompletos nao sao apresentados como fatos confirmados. Compras feitas hoje contam para determinar a posicao atual. O aviso e informativo e nao altera ledger, direitos ou snapshots.

## Integração de Incorporação Multi-Ativo (`INCORPORACAO`) e Regra Preventiva - 09/12/2026

- `CorporateEventType` passou a incluir `INCORPORACAO` e `CISAO`, e `NormalizedCorporateAction` passou a aceitar `ComplexCorporateActionKind` com `incorporation_spec`.
- `corporate_action_position_reader.py` carrega eventos globais `INCORPORACAO` exclusivamente sob gate fail-closed (`MATCHED`, `is_canonical=True`, `requires_review=False`, `effective_date` obrigatória, `source_quantity_factor=0`, `source_cost_allocation=0`, pernas em `corporate_event_destination_legs` com ISIN de 12 caracteres, fator positivo, `evidence_reference` e soma de alocações igual a `1`, além de evidência `MATCHED` com política fracionária válida).
- `expand_incorporation_movements()` em `corporate_action_multi_asset_timeline.py` projeta a extinção não tributável da origem e a entrada das cotas de destino com conservação exata de custo via `project_non_cash_corporate_action()`, registrando fluxos de leilão de frações (`CASH_SETTLEMENT`) ou pendências (`PENDING_SETTLEMENT`) e alimentando `portfolio_asset_corporate_lifecycle_service.py` para exibição em origem e destino.
- Regra preventiva adicionada em `b3_investor_area_adapter_service.py` para alertar sobre suspeita de incorporação com preço simbólico (`<= R$ 0,01`), acompanhada pela auditoria read-only `corporate_action_integrity_audit.py` e pelo CLI dry-run-first `backend/scripts/reconcile_rbrf11_rbrx11_incorporation.py`.
