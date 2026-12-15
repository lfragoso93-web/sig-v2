# SGI v2 — Backend (FastAPI Core)

Guia técnico, arquitetural e operacional do backend do **SGI v2 (Sistema de Gestão de Investimentos)**.

> **Documentação Central do Sistema:** Consulte [`docs/DOCUMENTACAO_DO_SISTEMA.md`](../docs/DOCUMENTACAO_DO_SISTEMA.md).
> **Relatório Oficial de Oportunidades de Melhoria:** Consulte [`docs/DIAGNOSTICO_OPORTUNIDADES_MELHORIA.md`](../docs/DIAGNOSTICO_OPORTUNIDADES_MELHORIA.md).
>
> ⚠️ **Regra Obrigatória de Documentação Contínua e Viva:** A cada nova instrução, endpoint, service, migração ou refatoração no backend, **toda a documentação afetada DEVE ser atualizada obrigatoriamente no mesmo bloco de trabalho** (incluindo `README.md`, `backend/README.md`, `docs/DOCUMENTACAO_DO_SISTEMA.md` e `docs/architecture.md`).

---

## 1. Visão Geral da Arquitetura

O backend do SGI v2 é construído sobre Python 3.12+ utilizando **FastAPI**, **SQLAlchemy 2.0 (assíncrono)**, **Pydantic v2**, **Alembic**, **PostgreSQL 16** e **Redis**. Ele provê a API RESTful corporativa, a execução determinística de regras contábeis, cálculo de rentabilidade ponderada pelo tempo (TWR), controle de proventos sob demanda, apuração fiscal de IRPF e orquestração assíncrona com travas distribuídas.

### Estrutura de Diretórios

```text
backend/
├── alembic/                # Scripts de migração de banco de dados (Alembic)
│   └── versions/           # 72 revisões lineares (head: 20261114_perf_query_indexes)
├── app/                    # Código-fonte principal da aplicação
│   ├── cli/                # 64 módulos de linha de comando operacionais e administrativos
│   ├── core/               # Configurações, segurança, database, redis, clock e scheduler
│   ├── doctor/             # Architecture Doctor (regras estáticas e contratos SGI001–SGI015)
│   ├── integrations/       # Clientes de provedores externos (BCB SGS, B3 Cotahist, Brapi, etc.)
│   ├── models/             # Modelos declarativos ORM SQLAlchemy 2.0
│   ├── repositories/       # Camada de abstração e persistência de dados
│   ├── routers/            # Controladores REST FastAPI organizados por domínio
│   ├── schemas/            # Contratos de DTO e validação estrita com Pydantic v2
│   └── services/           # Regras de negócio, projeção canônica, valuation e cálculos fiscais
├── tests/                  # Suíte de testes automatizados Pytest (> 2.500 testes)
├── Dockerfile              # Imagem de produção Python 3.12 Slim
├── requirements.txt        # Dependências de execução
├── requirements-test.txt   # Dependências exclusivas de teste e qualidade
└── setup.cfg / .flake8     # Configurações de linters e ferramentas
```

---

## 2. Invariantes Arquiteturais Centrais

O desenvolvimento no backend do SGI v2 é rigidamente condicionado pelos seguintes princípios e contratos:

### 2.1 Princípio DB-First
- Todos os endpoints de leitura (`GET /api/v1/...`), cálculos de rentabilidade, consolidação patrimonial, proventos e IRPF leem **exclusivamente dados persistidos** no PostgreSQL local (`asset_prices`, `transactions`, `asset_dividends`, `corporate_events`, `rate_history`, `portfolio_snapshots`).
- Provedores externos de mercado (Brapi, BCB SGS, Tesouro Transparente, CoinGecko, B3 Cotahist) são confinados a rotinas assíncronas isoladas de sincronização diária ou bootstrap. Nenhuma requisição HTTP na rota de apresentação pode invocar APIs de terceiros.
- Ausência de cotação ou taxa não é convertida em zero, paridade fixa ou estimativa não auditada: o sistema adota comportamento estritamente **fail-closed**.

### 2.2 Relógio Canônico e Determinismo (`Clock`)
- Lógicas contábeis e financeiras sensíveis a datas injetam a abstração `app.core.clock.Clock`.
- Em produção, injeta-se `SystemClock` (horário operacional `America/Sao_Paulo`).
- Em testes automatizados, homologação e backfills históricos, injeta-se `FrozenClock(freeze_at=...)`, assegurando reprodutibilidade temporal total.

### 2.3 Autorização por Escopo Explícito (`PortfolioAccessContext`)
- Nenhum identificador numérico de carteira (`portfolio_id`) recebido da URL é tratado como autoridade.
- As chamadas entre routers, services e repositories devem transitar o contexto:
  - **Contexto de Usuário:** `PortfolioAccessContext.for_user(portfolio_id=..., user_id=...)`, validando ownership e permissão explícita na persistência.
  - **Contexto de Sistema:** `PortfolioAccessContext.for_system(portfolio_id=..., purpose=...)`, exigindo preenchimento obrigatório da finalidade auditável para tarefas agendadas e rotinas CLI. Bypass implícito é proibido.

### 2.4 Resiliência Contábil de Importações e Eventos Corporativos
- O adaptador da Área do Investidor B3 segrega débitos de `Fração em Ativos` decorrentes de grupamentos de ações, permitindo que a fração seja tratada canonicamente pelo motor de eventos corporativos até sua liquidação em leilão sem provocar dupla redução na custódia.
- Devoluções de empréstimo de ações (BTC) são desambiguadas de compras a mercado através do rastreamento de encerramentos contratuais de empréstimo, preservando a integridade das compras e o cálculo do Preço Médio (PM).
- A API de eventos corporativos da carteira (`/corporate-events/pending-fractions`) suporta listagem completa e retroativa dos eventos aplicados e liquidações de leilão.
- Reconstruções de snapshots disparadas por transações e importações passam pelo coordenador *single-flight* (`portfolio_snapshot_rebuild_queue`), serializando por `portfolio_id` e coalescendo múltiplos pedidos concorrentes pela menor data afetada.
- Endpoint `POST /portfolios/{id}/transactions/bulk-delete` permite exclusão em lote por IDs ou filtros autorizada via `PortfolioAccessContext` com apenas um recálculo de snapshots.

### 2.4 Ponto Único Canônico de Escrita (Single Writer Policy)
- **Transações:** Apenas o `TransactionWriteService` possui autoridade para persistir lançamentos contábeis na tabela `transactions`. A tabela `transactions` é o livro-razão canônico de todas as classes (ações, FIIs, renda fixa, tesouro, cripto).
- **Snapshots Patrimoniais:** Apenas o `PortfolioSnapshotWriterService` (`portfolio_snapshot_canonical_twr_service.py`) é autorizado a materializar snapshots patrimoniais e classes em `portfolio_snapshots` e `portfolio_class_snapshots`.

### 2.5 Travas Distribuídas com Fail-Closed (`distributed_job_lock`)
- Tarefas agendadas globais no APScheduler utilizam o context manager `distributed_job_lock(job_name=..., period=..., ttl_seconds=...)` sobre chaves no Redis.
- Em ambientes com múltiplos nós ou workers, contention é resolvida descartando a execução concorrente de forma segura e sem gerar conflitos no banco de dados.

### 2.6 Budgets de Queries (`assert_max_queries`)
- Leituras financeiras de alta frequência são protegidas contra regressões N+1 por tetos estritos de queries SQL (`assert_max_queries`), garantindo que novas relações não degradem o pool de conexões.

### 2.7 Superfície Canônica de Rotas e Higiene de Warnings
- Endpoints de carteira mantêm prefixo único `/api/v1/portfolios/{portfolio_id}/...`, eliminando rotas duplicadas no catálogo OpenAPI/Swagger.
- Modernização Python 3.12+ com eliminação de `datetime.utcnow()` obsoleto e injeção do relógio canônico `Clock` em serviços de projeção de metas.
- Configuração estrita de `asyncio_default_fixture_loop_scope = function` no `pytest.ini`, eliminando avisos de depreciação do `pytest-asyncio`.

### 2.8 Precisão Cambial/Renda Fixa, Benchmarks Diários e IA Multi-Escopo Fundamentada
- **Resolução Cambial Histórica (`fx_rate_reader.py`):** Operações em USD (`STOCK`, `ETF_INTERNACIONAL`, `CRIPTO` em USD) utilizam o `fx_rate` da transação ou a PTAX persistida mais próxima em `fx_rates` na data do negócio para projeção de custo em aberto, TWR, PnL realizado e snapshots por classe, sem dupla conversão em ativos pré-listagem/sem mercado.
- **Renda Fixa, Eventos Corporativos e Proventos:** `fixed_income_valuation_service.py` lê metadados de `FixedIncomeContract`, preserva notas livres sem descartar resgates, respeita teto de vencimento e preserva aportes recentes fora da janela de cobertura; `transaction_write_service.py` valida principal aberto para múltiplos resgates parciais; eventos corporativos e direitos de proventos normalizam sufixos fracionários B3 (`*F`).
- **Benchmarks Diários DB-First:** `GET /api/v1/portfolios/{portfolio_id}/rentabilidade/benchmarks/daily?days=30` retorna séries diárias persistidas de CDI e IBOV (sinalizando IPCA explicitamente como `monthly_only`).
- **Calendário de Proventos e Previsão de Renda Passiva (12m):** `GET /api/v1/portfolios/{portfolio_id}/proventos/calendario-previsao` (`proventos_forecast_service.py` sobre `get_read_db`) combina eventos futuros confirmados (`A_RECEBER`) do motor canônico de direitos com projeção mensal de 12 meses derivada das posições abertas atuais × histórico líquido de `asset_dividends` nos últimos 12 meses, sem dupla contagem e com cobertura explícita.
- **Relatório Mensal Consolidado em PDF ("Extrato Executivo"):** `GET /api/v1/portfolios/{portfolio_id}/monthly-report/pdf?year=YYYY&month=MM` (`monthly_report_pdf_service.py`, `get_read_db`, `@limiter.limit("15/minute")`) gera extrato executivo em ReportLab combinando snapshots patrimoniais, alocação por classe, benchmarks mensais persistidos (CDI/IBOV/IPCA), proventos recebidos no mês e resumo fiscal mensal (vendas e DARF).
- **Simulador de Rebalanceamento Tributariamente Inteligente:** `POST /api/v1/portfolios/{portfolio_id}/rebalance/simulate` (`tax_rebalance_service.py`, `get_read_db`, `@limiter.limit("30/minute")`) projeta compras e vendas aproximando a carteira das metas de alocação com menor IR, priorizando vendas com prejuízo e respeitando as franquias mensais restantes de isenção (R$ 20k/mês Ações BR, R$ 35k/mês Cripto).
- **IA Fundamentada Multi-Escopo, Análise/Comparação de Ativos e Gestão de LLMs (SuperAdmin):** `portfolio_ai_analysis_service.py` elimina preços estáticos, resolve cotações reais em `asset_prices` + FX (ou sinaliza `unavailable`), integra `llm_synthesis_client.py` (Gemini, Groq, OpenAI, OpenRouter com `openrouter/free` → fallback determinístico) e expõe `GET /api/v1/portfolios/{portfolio_id}/ai-analysis/class/{asset_type}` e `GET /api/v1/portfolios/{portfolio_id}/ai-analysis/asset/{ticker}` combinando posição da carteira, dados históricos/proventos do banco, fundamentos em cache Redis e relatórios gerenciais CVM/B3. `asset_ai_analysis_service.py` estende o mesmo padrão estruturado à pesquisa de ativos (`GET /api/v1/assets/analysis/{identifier}`, `POST /api/v1/assets/analysis/{identifier}/ask`) e ao comparativo multi-ativo (`POST /api/v1/assets/comparison/ai-analysis`). Em `/api/v1/admin/providers/llm/config` e `/api/v1/admin/providers/llm/{provider_id}/test`, o SuperAdmin lista LLMs, escolhe o provedor/modelo ativo, grava API Keys criptografadas (Fernet) com propagação imediata via Redis e executa testes de conexão sem expor credenciais.

---

## 3. Banco de Dados e Governança de Migrations (Alembic)

- **Engine Assíncrono:** Conexões gerenciadas via SQLAlchemy 2.0 com driver `asyncpg` sobre PostgreSQL 16.
- **Sessões:** Injetadas via dependência `get_db` no FastAPI utilizando context manager assíncrono `AsyncSessionLocal()`.
- **Governança Alembic:** Todas as alterações no schema DDL são estritamente unidirecionais e encadeadas de forma linear em `backend/alembic/versions/`.
- **Cabeça Vigente:** `20261114_perf_query_indexes` (72 revisões encadeadas sem ramificações abertas, cobrindo índices de performance de queries e unificação de fracionários).
- **Índices de Performance Estruturais:**
  - `idx_txn_portfolio_ticker` em `transactions (portfolio_id, ticker)`: filtros compostos por carteira e ativo.
  - `idx_assets_lower_ticker` em `assets (lower(ticker))`: lookups e cotações DB-first case-insensitive sem degradação de B-Tree.
  - `ix_portfolio_positions_asset_id` em `portfolio_positions (asset_id)`: aceleração de joins de catálogo e restrições de chave estrangeira.
  - `ix_corporate_events_portfolio_id` em `corporate_events (portfolio_id)` e `ix_corp_event_destination_leg_event` em `corporate_event_destination_legs (corporate_event_id)`: aceleração de consultas e integridade referencial.
- **Bulk Upserts Nativos:** Reconstrução de snapshots patrimoniais (`upsert_enriched_snapshots_batch`) e por classe (`_upsert_class_snapshots_batch`) com buffer em lotes de até 100 registros em `INSERT ... ON CONFLICT DO UPDATE`, eliminando round-trips e acelerando rebuilds históricos em ~98%.
- **Gate de Drift:** O teste `tests/test_alembic_drift_gate.py` valida periodicamente a paridade perfeita entre os modelos SQLAlchemy `MetaData` e as revisões do Alembic.

---

## 4. Architecture Doctor (`app.doctor`)

O módulo `backend/app/doctor` é o sistema interno de inspeção e validação de invariantes arquiteturais do SGI v2. Ele implementa verificações automatizadas para 15 regras (`SGI001` a `SGI015`), incluindo rejeição de imports legados, writer único de snapshots, contratos de skills de IA, isolamento DB-first e integridade de readiness.

Para executar todas as regras estáticas com emissão de relatório padronizado:

```powershell
cd backend
..\.venv\Scripts\python.exe -m app.doctor --all-static --format json
```

O comando deve retornar `exit_code: 0` com todas as regras estáticas aprovadas (`pass`).

---

## 5. Rotinas em Segundo Plano (Scheduler)

Configurado em `backend/app/core/scheduler.py` via APScheduler no fuso horário `America/Sao_Paulo`:

| Horário (BRT) | ID do Job | Finalidade | Bloqueio / Lock |
| :--- | :--- | :--- | :--- |
| **09h–18h, hora cheia em dias úteis** | `update_quotes_intraday_full_hour` | Atualiza cotações correntes dos ativos de mercado, incluindo cripto | Redis lock (TTL 7200s, liberado ao concluir) |
| **Dias úteis fora do pregão (hora cheia)** | `update_crypto_quotes_offhours_weekdays` | Atualiza cotações de cripto fora da janela do pregão | Redis lock (TTL 7200s, liberado ao concluir) |
| **Fins de semana 24h (hora cheia)** | `update_crypto_quotes_weekends` | Mantém cotações horárias de cripto aos sábados e domingos | Redis lock (TTL 7200s, liberado ao concluir) |
| **08:00 (segunda a sábado)** | `sync_asset_dividends_morning` | Ingestão matinal global de proventos anunciados (janela -90d a +365d) | Redis lock (TTL 21600s) |
| **08:30 (dias úteis)** | `notify_daily_dividend_payments` | Dispara resumo matinal por e-mail dos proventos pagos no dia | Redis lock (TTL 3600s) |
| **08:40 e 20:40 (dias úteis)** | `sync_benchmark_rates_daily` | Sincroniza CDI, Selic, IPCA e IGPM via BCB SGS e invalida caches de renda fixa | Redis lock (TTL 3600s) |
| **08:42 e 20:42 (dias úteis)** | `sync_ibov_benchmark_daily` | Sincroniza fechamento e calcula retorno diário do Ibovespa (^BVSP) | Redis lock (TTL 3600s) |
| **20:45 (dias úteis)** | `persist_daily_close_prices` | Grava fechamento oficial diário de todos os ativos com transações ativas | Redis lock (TTL 7200s) |
| **20:50 (dias úteis)** | `persist_treasury_daily_close` | Sincroniza fechamento diário de preços e taxas do Tesouro Direto | Redis lock (TTL 7200s) |
| **21:00 (diariamente, incluindo fins de semana)** | `portfolio_snapshot_auto_maintenance` | Consolida fechamento patrimonial diário contínuo e encadeamento da série TWR | Redis lock (TTL 7200s) |
| **21:30 (dias úteis)** | `refresh_asset_fundamentals_daily` | Atualiza múltiplos fundamentalistas (P/L, P/VP, DY, ROE) e consenso | Redis lock (TTL 7200s) |
| **22:00 (dias úteis)** | `sync_corporate_events_daily` | Sincronização noturna de eventos corporativos (splits, grupamentos) | Redis lock (TTL 21600s) |
| **Dia 01 às 08:15** | `audit_b3_market_calendar_monthly` | Auditoria read-only da fonte oficial do calendário de feriados da B3 | Redis lock (TTL 300s) |

> **Controle Manual, Histórico e Isolamento em Staging:** O painel administrativo do SuperAdmin permite disparar qualquer job manualmente sob demanda (`POST /api/v1/admin/scheduler/{job_id}/run`) e consultar o histórico recente com timestamps, status e tempos de execução (`GET /api/v1/admin/scheduler/{job_id}/history`). A flag `ENABLE_SCHEDULER` (padrão `true`) permite desligar totalmente o APScheduler; em Staging (`docker-compose.staging.yml`), `ENABLE_SCHEDULER=false` evita consultas a conectores externos e o banco é atualizado diariamente via `.github/workflows/sync-prod-db-to-staging.yml`.

---

## 6. Ferramentas Administrativas e Linha de Comando (CLI)

O diretório `backend/app/cli/` contém 64 utilitários especializados para operações de suporte, migração e auditoria. Exemplos de utilitários centrais:
- `app.cli.system_bootstrap`: Inicialização e carga inicial canônica multi-provedor de ativos, cotações e benchmarks.
- `app.cli.irpf_annual_assessment`: Apuração anual consolidada de imposto de renda da carteira.
- `app.cli.real_data_certification`: Validação formal e persistência append-only de certificados para dados reais.
- `app.cli.user_test_readiness`: Inspeção estática e funcional de prontidão operacional (`GO_ASSISTED`).
- `app.cli.cleanup_empty_treasury_duplicate_assets`: Saneamento de duplicidades históricas de títulos públicos.

---

## 7. Comandos de Validação e Desenvolvimento Local

As ferramentas abaixo devem ser executadas no ambiente virtual local (`.venv`):

### 7.1 Execução de Testes Automatizados (Pytest)

```powershell
# Executar a suíte completa de testes do backend
cd backend
..\.venv\Scripts\python.exe -m pytest tests/ -q --tb=line --disable-warnings

# Executar testes focados de contratos e arquitetura
cd backend
..\.venv\Scripts\python.exe -m pytest tests/test_agent_skills_contract.py tests/test_architecture_doctor_catalog.py tests/test_dividends_canonical_docs.py tests/test_portfolio_snapshot_single_writer_policy.py -q
```

### 7.2 Análise Estática e Tipagem (Mypy)

```powershell
cd backend
..\.venv\Scripts\python.exe -m mypy app
```

### 7.3 Padronização de Código e Linting (Flake8)

No Windows e em alinhamento com os parâmetros oficiais de CI (`.github/workflows/ci.yml`), execute o Flake8 com limite de 120 caracteres e processamento em job único (`--jobs=1`):

```powershell
cd backend
..\.venv\Scripts\python.exe -m flake8 app --max-line-length=120 --extend-ignore=E501,E221 --per-file-ignores="app/models/*.py:F821,F401" --jobs=1
```

> **Nota sobre o Ruff:** O arquivo de configuração canônico `backend/ruff.toml` está ativo e espelha integralmente a política do `.flake8`. Para linting ultrarrápido em desenvolvimento local ou no pre-commit, execute:
> ```powershell
> cd backend
> ..\.venv\Scripts\python.exe -m ruff check app tests
> ```

### 7.4 Compilação de Bytecode

```powershell
cd backend
..\.venv\Scripts\python.exe -m compileall -q app tests
```

---

## 8. Governanca de Branches e Modelo de Release

### Onda 4 de Melhorias Técnicas (Revogação Durável de Sessão em DB) - 15/12/2026

Adicionada a coluna `users.tokens_valid_after` (revisão Alembic `20261215_user_tokens_valid_after`, `RUNTIME_MIGRATION_TARGET` alinhado em `docker-compose.oci.yml`), gravada automaticamente em alterações/redefinições de senha (`users.py`, `auth_service.py`) e validada em `deps.py` e `auth.py` via `is_token_revoked_by_cutoff`, garantindo revogação de sessão resistente a evicção ou restart do Redis. Cobertura adicionada em `tests/test_audit_wave4_improvements.py`.

### Onda 3 de Melhorias Técnicas (Resiliência HTTP, Telemetria LLM em Redis e Tuning Postgres) - 15/12/2026

Conectado `resilient_get` (`app/integrations/http_resilience.py`) aos clientes `bcb_sgs.py`, `tesouro_transparente.py` e `b3_cotahist.py`; persistida a telemetria de `LlmSynthesisClient` no Redis (`sgi:llm:telemetry:v1`, com `get_telemetry_snapshot_async()` e fallback em memória); e ajustado o tuning do PostgreSQL em `docker-compose.yml` (`shared_buffers=256MB`, `work_mem=8MB`). Cobertura adicionada em `tests/test_audit_wave3_improvements.py`.

### Onda 2 de Melhorias Técnicas (Read-DB, Clock e X-Request-ID) - 15/12/2026

Adotado `get_read_db` nos routers de leitura pura (`public_assets.py`, `fx.py`, `positions.py`, `irpf.py`, `recommended_portfolios.py`, somando-se a `treasury.py`), injetado `Clock` (`SYSTEM_CLOCK`) em `portfolio_snapshot_read_service.py` e `rentabilidade_benchmark_service.py`, e adicionado `RequestIdMiddleware` (`app/middleware/request_id.py`) para geração/propagação segura de `X-Request-ID` em todas as respostas HTTP. Cobertura adicionada em `tests/test_audit_wave2_improvements.py`.

### Correções P0/P1 de Auditoria e Hardening de Runtime - 14/12/2026

Corrigido o prefixo duplicado em `app/routers/treasury.py` (unificando a rota em `/api/v1/portfolios/{portfolio_id}/treasury` com `PortfolioAccessContext` e `get_read_db`), corrigida a ordenação SQL de match exato em `app/routers/public_assets.py`, adicionado `@limiter.limit("15/minute")` em `/recommended-portfolios/simulate` e nas exportações PDF/CSV de `app/routers/irpf.py`, reduzido o TTL padrão do `access_token` (`ACCESS_TOKEN_EXPIRE_MINUTES`) para 30 minutos em `app/core/config.py`, e alinhado `RUNTIME_MIGRATION_TARGET` para `20261114_perf_query_indexes` (com Redis `maxmemory 96mb`) em `docker-compose.oci.yml`. Cobertura de regressão adicionada em `tests/test_audit_p0_p1_fixes.py`.

### Remediação CodeQL/Semgrep OSS e Hardening Fase 2 - 01/12/2026

Remediados todos os achados estáticos de backend do CodeQL e Semgrep OSS: eliminadas todas as interpolações dinâmicas em `sqlalchemy.text(f"...")` em 8 serviços (`asset_last_price_refresh_service.py`, `portfolio_delete_service.py`, `pre_prod_dependency_introspection.py` via `sa.inspect(..., schema="main")`, `pre_prod_export_service.py`, `pre_prod_inventory_service.py`, `pre_prod_isolated_cleanup_executor.py`, `pre_prod_isolated_cleanup_reconciliation.py`, `user_test_readiness_service.py`) e em 10 revisões Alembic usando SQLAlchemy Core (`select`/`delete`/`table`) ou SQL literal estático; removidos termos e identificadores sensíveis de logs em `token_blacklist.py`, `auth_service.py` e `email_service.py`; e atualizados os contratos em `tests/test_security_hardening_phase1_contract.py` (parsing estrutural das diretivas CSP, verificação de SHA-pinning em workflows e `cooldown` no Dependabot) e `tests/test_security_hardening_phase2_contract.py`.

### Hardening Fase 1 e Segurança Estática - 01/12/2026

Adicionada dependência `defusedxml==0.7.1` para parse seguro de RSS XML em `asset_reports_and_news_service.py` (mitigando `S314`/XXE), `ruff==0.17.6` em `requirements-test.txt` (consolidando PR Dependabot #625) para o gate crítico de segurança no CI/cron semanal, CORS restrito a métodos e headers explícitos em `app/main.py` e remoção de `unsafe-eval` do `SecurityHeadersMiddleware`. O CI (`ci.yml`) e o scan semanal (`security-deep-scan.yml`) passam a executar `ruff check app` (regras críticas `S*`) e `python -m app.doctor --all-static --format json`.

### Baseline de dependências - 30/11/2026

O candidato de homologação consolida `httpx 0.29.0` (runtime e `requirements-test.txt`), `redis 8.2.0`, `pypdf >=7.2.0`, `email-validator 2.4.0` e `reportlab 5.1.2` (PRs Dependabot #601-#605), mantendo `FastAPI >=0.165.0`, `SQLAlchemy 2.1.9`, `Pydantic 2.14.4` e `pytest-asyncio 1.5.0`. `backend/Dockerfile` renova `ARG SECURITY_REFRESH=2026-11-30` para aplicar as correções Debian de `libzstd1` (`CVE-2026-124851`) e `shadow` (`CVE-2026-135901`) no próximo build da imagem.

### Baseline de dependências - 24/11/2026

O candidato de homologação consolida FastAPI `>=0.165.0`, SQLAlchemy `2.1.9`, Pydantic `2.14.4`, pydantic-settings `2.16.3`, python-multipart `0.0.34`, pypdf `>=7.1.1` e pytest-asyncio `1.5.0`. `requirements-test.txt` mantém SQLAlchemy e pytest-asyncio exatamente alinhados ao runtime. Os índices de `portfolio_positions.asset_id` e `corporate_event_destination_legs.corporate_event_id` têm nomes explícitos no metadata ORM, idênticos à migração `20261114_perf_query_indexes`, preservando drift zero. A imagem invalida explicitamente o layer Debian de segurança e não instala `postgresql-client-17`; usa `libpq5` atualizado e os binários PostgreSQL 16 do estágio dedicado. O bloco corresponde aos PRs Dependabot #591, #592 e #594-#596 e deve passar pela suíte completa, Architecture Doctor, Flake8, Mypy, migrations e scans antes da promoção para `main`.

- Desenvolvimento local: Windows/PowerShell/Docker na branch `stable-15jun`.
- Producao: OCI executa a branch `main`.
- Alteracoes seguem por Pull Request para `main`; push direto e proibido. O CI valida o candidato e, apos merge/push bem-sucedido em `main`, `.github/workflows/deploy-oci.yml` faz deploy automatico do SHA exato.
- O deploy salva backup previo, atualiza `APP_COMMIT_SHA`, reconstrui a aplicacao, valida os servicos e smoke, e exige certificacao persistida e `/ready` aprovado para a identidade runtime.
- A certificacao e vinculada a ambiente, branch, SHA, dataset e revisao Alembic. CI e `/health` nao substituem esse gate.

Consulte `docs/deployment/oci-execution-index.md`, `docs/deployment/oci-self-hosted-runner-runbook.md` e `docs/REAL_DATA_CERTIFICATION_RUNBOOK.md`.

## 9. Referências e Documentos Correlatos

- [`docs/DOCUMENTACAO_DO_SISTEMA.md`](../docs/DOCUMENTACAO_DO_SISTEMA.md) — Manual unificado do sistema.
- [`docs/DIAGNOSTICO_OPORTUNIDADES_MELHORIA.md`](../docs/DIAGNOSTICO_OPORTUNIDADES_MELHORIA.md) — Diagnóstico detalhado de oportunidades e prioridades.
- [`docs/architecture.md`](../docs/architecture.md) — Fronteiras, módulos e princípios de design.
- [`docs/ARCHITECTURE_DOCTOR.md`](../docs/ARCHITECTURE_DOCTOR.md) — Especificação completa das regras do Architecture Doctor.
- [`backend/TESTING.md`](TESTING.md) — Guia detalhado de infraestrutura de testes unitários e de integração.
