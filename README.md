# SGI — Sistema de Gestão de Investimentos

> **Documentação Completa da Aplicação:** Consulte o manual técnico unificado em [`docs/DOCUMENTACAO_DO_SISTEMA.md`](docs/DOCUMENTACAO_DO_SISTEMA.md).
> **Roadmap vivo:** [`docs/ROADMAP.md`](docs/ROADMAP.md).
> **Guias Técnicos Dedicados:** Backend em [`backend/README.md`](backend/README.md) | Frontend em [`frontend/README.md`](frontend/README.md).
>
> ⚠️ **Regra Obrigatória de Documentação Contínua e Viva:** A cada nova instrução, implementação, correção de bug, refatoração, migração ou criação de recurso/rota no código, **toda a documentação afetada DEVE ser atualizada obrigatoriamente no mesmo bloco de trabalho** (incluindo `README.md`, `docs/ROADMAP.md`, `docs/DOCUMENTACAO_DO_SISTEMA.md`, `backend/README.md`, `frontend/README.md` e arquivos de domínio). Nenhuma entrega de software é considerada completa com documentação divergente ou defasada.

Plataforma corporativa e determinística para acompanhamento, consolidação patrimonial, rentabilidade ponderada pelo tempo (TWR), Proventos, apuração fiscal de IRPF e simulação financeira de carteiras multiclasse.
- **Backend:** Python 3.12+, FastAPI, SQLAlchemy 2.0 Async (`asyncpg`), Alembic (head `20261114_perf_query_indexes`, 72 revisões), PostgreSQL 16, Redis 7 e APScheduler (12 jobs canônicos).
- **Frontend:** React 19 (`^19.3.1`), TypeScript 6 (`^6.0.3`, major 7 bloqueado até compatibilidade do `typescript-eslint`), Vite 8 (`^8.4.0`), Tailwind CSS v4 (`^4.3.4`), TanStack Query v5 (`^5.108.4`), Recharts (`^3.11.1`), Zustand e Vitest.

### Expansão da IA para Análise de Ativos e Aba Comparativa por IA - 02/12/2026

`stable-15jun` expande a lógica fundamentada da IA (usando o LLM configurado pelo SuperAdmin com fallback determinístico e `openrouter/free` no catálogo OpenRouter) para as duas ferramentas de pesquisa de ativos:
- **Análise Individual de Ativos (`AssetAnalysisPage.tsx` + `asset_ai_analysis_service.py`):** síntese JSON estruturada com **Leitura de Valuation**, **Perfil e Aderência**, pontos fortes/atenção e confronto com relatórios CVM/B3 (Fundos.NET PDF e ITR/DFP/FRE), badge do motor/LLM ativo e caixa interativa **"Perguntar à IA sobre o ativo"** (`POST /api/v1/assets/analysis/{identifier}/ask`).
- **Comparador de Ativos com Aba de IA (`AssetComparisonPage.tsx` + `POST /api/v1/assets/comparison/ai-analysis`):** nova aba **`Análise Comparativa por IA`** ao lado da **`Tabela Comparativa`** (100% DB-first com carga em lote de preços/proventos + fundamentos/relatórios em cache), entregando síntese comparativa, destaques por critério (Score, Valuation, Dividend Yield, Desempenho e Qualidade/Vacância), ranking card-a-card, diferenças principais, leitura por objetivo e ressalvas de classe/moeda.

### Revisão de Cálculos Financeiros, Rentabilidade Diária e IA Multi-Escopo Fundamentada - 01/12/2026

`stable-15jun` consolida quatro ondas integradas de precisão contábil, transparência analítica e inteligência fundamentada:
- **Onda 1 — Integridade Contábil e Valuation Canônico:** Correção da dupla conversão USD em ativos pré-listagem/sem mercado (`portfolio_canonical_valuation_service.py`), resolução de PTAX histórica na data da transação em projeções de posição, TWR, PnL realizado, snapshots de classe e `transactions` (`fx_rate_reader.py`), normalização automática de fracionários `*F` antes de eventos corporativos e dividendos, correção do parser de notas/contrato/vencimento/fallback e sinal do PnL de Renda Fixa (`fixed_income_valuation_service.py`, `irpf_bens_direitos_service.py`), suporte a múltiplos resgates parciais em Renda Fixa (`transaction_write_service.py`), inclusão de vendas/taxas FIFO no Tesouro (`treasury_service.py`), carregamento de snapshots e resumo canônico em Metas (`goals_service.py`), correção da variação diária de ativos USD e isolamento de chave Redis do resumo legado (`portfolio_service.py`), acumulação de fluxos/dividendos em dias com lacuna de preço no TWR e alinhamento de chaves `summary.v2` em `performance_service.py`.
- **Onda 2 — Consistência de Métricas e Moeda na UI:** Alinhamento BRL em `rentabilidade_asset_result_service.py`, `asset_portfolio_insight_service.py` e `proventos_service.py`, correção de data local em `ResumePage.tsx` e formatação explícita na moeda original (`BRL`/`USD`) em `PatrimonioPage.tsx` e `AssetDetailDrawer.tsx`.
- **Onda 3 — Rentabilidade Diária na Tabela (`7d` / `15d` / `30d`):** Novo endpoint DB-first `GET /api/v1/portfolios/{portfolio_id}/rentabilidade/benchmarks/daily` com séries diárias de CDI e IBOV (mantendo IPCA explicitamente `monthly_only`) e nova visão tabular diária em `RentabilidadeChart.tsx` preservando integralmente os períodos mensais existentes.
- **Onda 4 — IA de Carteira Ativa Fundamentada (Carteira, Classe e Ativo + Relatórios Gerenciais + Painel LLM SuperAdmin):** Remoção de preços estáticos/irreais em `portfolio_ai_analysis_service.py` e `recommended_portfolio_service.py` (substituídos por cotações reais do PostgreSQL + FX + timestamp ou status explícito `unavailable`), criação de `llm_synthesis_client.py` (Gemini, Groq, OpenAI, OpenRouter → fallback determinístico), endpoints `GET /api/v1/portfolios/{portfolio_id}/ai-analysis/class/{asset_type}` e `GET /api/v1/portfolios/{portfolio_id}/ai-analysis/asset/{ticker}` integrando posição na carteira, histórico/proventos no banco, múltiplos em cache (`refresh_asset_fundamentals_daily`) e relatórios gerenciais CVM/B3 (Fundos.NET PDF e ITR/DFP/FRE) em `AnalisePage.tsx`, além do seletor administrativo de LLM e cadastro de API Keys criptografadas (Fernet) em **Configurações do Sistema** (`LlmConfigPanel.tsx`, `/api/v1/admin/providers/llm/config` e `/api/v1/admin/providers/llm/{provider_id}/test`).

### Hardening Host OCI Fase 2C (Auditd Baseline, Banners, Cron, PAM e SSH Case-Insensitive) - 01/12/2026

`stable-15jun` corrige a verificação case-insensitive de `sshd -T` em `scripts/oci_ssh_hardening.sh` (`grep -Fixq` para `LogLevel VERBOSE`), expande `scripts/oci_host_hardening.sh` com regras baseline do `auditd` (`/etc/audit/rules.d/99-sgi-baseline.rules` + `augenrules --load`), pacotes leves `acct` e `libpam-pwquality`, permissões restritivas em `/etc/crontab`/`/etc/cron.*` e banners legais completos em `/etc/issue` e `/etc/issue.net`, e adiciona envio semanal de resumo/alertas por e-mail SMTP (reaproveitando o Brevo configurado em `.env` com `SGI_AUDIT_EMAIL_TO` e `SGI_AUDIT_NOTIFY_ON_OK` em `/etc/sgi-security-audit.env`) em `scripts/oci_host_security_audit.sh`.

### Remediação Completa de Alertas CodeQL e Semgrep OSS (100/100) - 01/12/2026

Após a ativação da varredura profunda semanal (`security-deep-scan.yml`), todos os **100 alertas** abertos de Code Scanning (4 CodeQL `high` + 96 Semgrep OSS) foram remediados na raiz: fixação por commit SHA completo (40 hex) de todas as GitHub Actions em `.github/workflows/ci.yml` e `.github/workflows/security-deep-scan.yml` (61 alertas); inclusão de `cooldown.default-days: 7` em todos os ecossistemas do `.github/dependabot.yml` (6 alertas); substituição de `sqlalchemy.text(f"...")` por expressões SQLAlchemy Core, `sa.inspect(..., schema="main")` e SQL estático sem interpolação em 8 serviços e 10 migrações Alembic (24 alertas); sanitização de logs sem exposição de credenciais ou identificadores sensíveis em `token_blacklist.py`, `auth_service.py` e `email_service.py` (3 alertas); uso de `proxy_set_header Host $proxy_host;` em `frontend/nginx.conf` (2 alertas); e validação estrutural por diretiva CSP em `backend/tests/test_security_hardening_phase1_contract.py` (4 alertas CodeQL `py/incomplete-url-substring-sanitization`).

### Janela Quinzenal Automatizada de Updates e Reboot Condicional - 01/12/2026

`stable-15jun` adiciona `scripts/oci_host_maintenance.sh` e o timer systemd quinzenal `sgi-host-maintenance.timer` (dias 1 e 15 às 06:00 UTC / 03:00 BRT, `Persistent=false` para nunca disparar fora da madrugada), instalado por `scripts/oci_host_hardening.sh`. A janela aplica patches de segurança via `unattended-upgrade`, limpa kernels/pacotes obsoletos e, somente quando `/var/run/reboot-required` existir, executa `CHECKPOINT` limpo no PostgreSQL e agenda `shutdown -r +1` (containers retornam via `restart: unless-stopped`).

### Consolidação Dependabot (#618–#626), Correção Alerta #97 (`minimatch`) e Hardening Lynis - 01/12/2026

`stable-15jun` consolida os 8 PRs seguros do Dependabot (`#618` `nginx:1.31.0-alpine`, `#619` `actions/dependency-review-action@v5` + `actions/github-script@v9` fixados por SHA, `#621`/`#623` `vitest` + `@vitest/coverage-v8 ^5.1.2`, `#622` `lucide-react ^1.83.0`, `#624` `@hookform/resolvers ^7.0.9`, `#625` `ruff==0.17.6`, `#626` `jsdom ^31.0.1`), atualiza o override `minimatch 11.0.8` (corrigindo os alertas Dependabot HIGH `#97` / `CVE-2026-140008` e MEDIUM `#98` / `CVE-2026-140006`), adiciona travas `ignore` de `semver-major` para `postgres`, `python`, `node` e `redis` em `.github/dependabot.yml` (fechando os PRs incompatíveis `#612`, `#614`–`#617`, `#620`) e amplia `scripts/oci_host_hardening.sh` + `scripts/oci_ssh_hardening.sh` com controles adicionais do Lynis (`sysctl` compatível com Docker, bloqueio de core dumps, blacklist de protocolos legados, banners legais, `login.defs`, `libpam-tmpdir`, `debsums`, `apt-show-versions`, `auditd`, `LogLevel VERBOSE`, `MaxSessions 2`, `TCPKeepAlive no`, `Compression no`).

### Fase 2B — Hardening SSH Anti-Lockout e Timer Diário de Backup Off-Site - 01/12/2026

`stable-15jun` entrega a **Fase 2B**: `scripts/oci_ssh_hardening.sh` (hardening OpenSSH com trava anti-lockout em `authorized_keys`, validação `sshd -t` com rollback automático, preservação de `OCI_SSH_PORT` e instalação de `sshguard`), `scripts/oci_offsite_backup_install_timer.sh` (timer diário `systemd` para cópia off-site criptografada), verificação de SSH/`sshguard` integrada em `scripts/oci_host_security_audit.sh` e cobertura `bash -n` + verificação contínua de Actions fixadas por commit SHA no CI. Documentação completa em `docs/deployment/oci-host-hardening-runbook.md`.

### Hardening de Borda Cloudflare Free e Fase 2 na VM OCI - 01/12/2026

A borda Cloudflare (`lfconsultoria.dpdns.org`, plano Free) foi endurecida e verificada ao vivo (`always_use_https: on`, `min_tls_version: 1.2`, HSTS `max-age=31536000` + `nosniff`, `email_obfuscation: off`, 5 WAF Custom Rules incluindo `Managed Challenge` fora do Brasil e para `threat_score > 10`, 1 regra de Rate Limiting em `POST /api/v1/auth/*`, Cache Bypass em `/api/*` e `/index.html`, bloqueio de AI Scrapers e alertas por e-mail de Tunnel Health e HTTP DDoS; documentação em `docs/deployment/oci-cloudflare-tunnel-runbook.md`). Para a **Fase 2 na VM OCI** (mantendo acesso SSH intocado para a Fase 2B), foram adicionados os scripts idempotentes `scripts/oci_host_hardening.sh` (`unattended-upgrades` sem reboot automático, `/etc/docker/daemon.json` com `live-restore`, `no-new-privileges` e rotação de logs, permissões restritivas e timer semanal `systemd`), `scripts/oci_host_security_audit.sh` (auditoria contínua read-only + **Lynis**) e `scripts/oci_offsite_backup_sync.sh` (backup off-site criptografado assimetricamente com `age`/`gpg` para OCI Object Storage 20 GB Free ou Cloudflare R2 10 GB Free), com runbook dedicado em `docs/deployment/oci-host-hardening-runbook.md` e `docs/deployment/oci-cloud-init.yaml` atualizado.

### Hardening de Produção Fase 1 e Scans Gratuitos Regulares - 01/12/2026

`stable-15jun` fortalece o runtime OCI em `docker-compose.oci.yml` (`no-new-privileges:true`, `cap_drop: [ALL]` com mínimo estrito para `backend`, `read_only: true` + `tmpfs` em `redis`/`backend`/`frontend`/`cloudflared`, `pids_limit`, `sysctls` `net.ipv4.ip_unprivileged_port_start=80` no Nginx não-root e pin `cloudflare/cloudflared:2026.11.2`), adiciona `HSTS` e `Content-Security-Policy` endurecidos sem `unsafe-eval` em `frontend/nginx.conf` e `SecurityHeadersMiddleware`, restringe métodos/headers explícitos de CORS em `backend/app/main.py` e substitui `xml.etree.ElementTree` por `defusedxml==0.7.1` no leitor RSS de notícias. No CI/CD gratuito, `.github/workflows/ci.yml` ativa `dependency-review-action`, `ruff` (regras críticas de segurança), `python -m app.doctor --all-static --format json`, validação do Compose OCI e smoke test do container frontend endurecido; `.github/workflows/security-deep-scan.yml` expande o cron semanal para cobrir Trivy `fs`/imagens base/frontend, `pip-audit`, `audit-ci`, Ruff, Semgrep CE, Architecture Doctor e abertura automática de Issue `security` em falhas agendadas; `.github/dependabot.yml` passa a monitorar `docker` e `docker-compose` em `stable-15jun`; e `.trivyignore` remove 3 CVEs obsoletas do Nginx 1.28.x. Alterações de acesso SSH permanecem fora do escopo desta fase.

### Baseline de segurança e dependências - 01/12/2026

`stable-15jun` eleva a imagem web para `nginx:1.30.8-alpine` (corrigindo o alerta Trivy MEDIUM #445 / `CVE-2026-132779`) e consolida os PRs Dependabot #609 (`eslint ^10.16.0`) e #612 (`cross-spawn 7.1.2`, corrigindo o alerta Dependabot CRITICAL #96 / `CVE-2026-137199`), zerando os alertas Trivy, Dependabot e CodeQL após nova varredura em `main`.

### Baseline de segurança e dependências - 30/11/2026

`stable-15jun` consolida os PRs Dependabot #599-#608 e renova o layer Debian do backend (`ARG SECURITY_REFRESH=2026-11-30`) para mitigar os alertas Trivy #442 (`libzstd1` HIGH / `CVE-2026-124851`) e #443-#444 (`login.defs`/`passwd` / `CVE-2026-135901`). O backend atualiza `httpx 0.29.0`, `redis 8.2.0`, `pypdf >=7.2.0`, `email-validator 2.4.0` e `reportlab 5.1.2`; o frontend atualiza `react-router-dom ^7.18.7`, `@types/react ^19.3.3`, `@tanstack/react-query ^5.108.4`, `recharts ^3.11.1`, `vite ^8.4.0`, `autoprefixer ^10.7.0`, `postcss ^8.5.33` e `typescript-eslint ^8.74.0`. Alertas Trivy/CodeQL antigos só são encerrados após nova análise do SHA publicado em `main`.

### Baseline de segurança e dependências - 24/11/2026

`stable-15jun` consolida os PRs Dependabot #584, #585, #588 e #590-#596 em um único candidato validável. O backend usa FastAPI `>=0.165.0`, SQLAlchemy `2.1.9`, Pydantic `2.14.4`, pydantic-settings `2.16.3`, python-multipart `0.0.34`, pypdf `>=7.1.1` e pytest-asyncio `1.5.0`; o frontend atualiza Lucide `^1.77.0`, Zustand, Tailwind/Vite, Vitest/Coverage `5.1.1`, ESLint e typescript-eslint. A imagem web usa Nginx `1.30.7-alpine`, versão corrigida para os achados HIGH/CRITICAL observados no gate Trivy. O backend invalida explicitamente o layer de atualização Debian e mantém apenas `libpq5` com os binários canônicos PostgreSQL 16 copiados do estágio dedicado. Alertas CodeQL antigos só são considerados encerrados após nova análise do SHA publicado.

## Ambientes de desenvolvimento/staging e producao

O SGI v2 opera exclusivamente em duas maquinas isoladas na OCI (100% Always Free): **OCI Staging** (`sgi-staging-a1-01`, `https://sgi-staging.lfconsultoria.dpdns.org`, branch `stable-15jun`, com replica isolada do banco de producao) como unico ambiente de desenvolvimento e validacao, e **OCI Producao** (`sgi-prod-a1-01`, `https://sgi.lfconsultoria.dpdns.org`, branch `main`). O ambiente local Windows/Docker foi descontinuado.

**Regra obrigatoria:** todo desenvolvimento e validacao ocorrem na maquina de **Staging OCI** (`stable-15jun`, `SIG v2 CI/CD` + `Deploy to OCI Staging`). Somente apos validado em Staging, a entrega e promovida para producao (`main`) via Pull Request. Apos o merge e CI aprovado em `main`, GitHub Actions executa deploy automatico no SHA exato na maquina de producao, salva backup pre-deploy e valida servicos, smoke, certificacao e `/ready`. Nao desenvolva nem atualize a producao manualmente por SSH ou Compose. Consulte `docs/deployment/oci-staging-runbook.md` para Staging e `docs/deployment/oci-execution-index.md` para o release produtivo.

## Suite de Ferramentas e Simuladores

A suite de ferramentas operacionais e de simulação reside sob `/carteira/ferramentas/*`:
- **Calculadora de Aportes/Rendimentos:** `/carteira/ferramentas/rendimentos` (juros compostos e aportes futuros);
- **Simulador de Renda Fixa:** `/carteira/ferramentas/renda-fixa` (dedução tributária regressiva ou isenção automática por taxonomia do produto);
- **Comparador de Ativos:** `/carteira/ferramentas/comparador` (análise comparativa simultânea de múltiplos e indicadores de até 5 ativos lado a lado);
- **Página de Análise de Ativos:** `/carteira/ferramentas/analise-ativos` (mergulho profundo por ticker com gráficos e múltiplos);
- **Carteiras Recomendadas por IA:** `/carteira/ferramentas/recomendacoes` (alocações institucionais de referência guiadas por IA para Patrimônio, Proventos e Performance, com simulação matemática por capital aportado).

Todas as ferramentas operam em memória e não modificam a custódia da carteira. Fórmulas, fontes e limites estão em [`docs/TOOLS_CALCULATORS.md`](docs/TOOLS_CALCULATORS.md).

No cadastro de Renda Fixa, o nome do título inclui o emissor, o tipo do produto define o tratamento fiscal e a carência é omitida sob liquidez diária. A taxonomia e as regras estão descritas em [`docs/FIXED_INCOME_TAXONOMY_INVENTORY.md`](docs/FIXED_INCOME_TAXONOMY_INVENTORY.md).

## Branches e releases

- OCI/staging (`sgi-staging-a1-01`, `https://sgi-staging.lfconsultoria.dpdns.org`): ambiente oficial de desenvolvimento e validacao na branch `stable-15jun`, com replica isolada do banco, scheduler/consultas externas desativadas (`ENABLE_SCHEDULER=false` em `docker-compose.staging.yml`), sincronizacao diaria noturna do banco de producao (`.github/workflows/sync-prod-db-to-staging.yml`, 23:30 BRT) e deploy automatico apos CI aprovado.
- OCI/producao (`sgi-prod-a1-01`, `https://sgi.lfconsultoria.dpdns.org`): branch `main`.
- Alteracoes chegam a `main` somente por Pull Request a partir de `stable-15jun` ja validada em Staging; push direto em `main` e proibido.
- Apos merge e CI aprovado para o push em `main`, GitHub Actions executa deploy automatico no SHA exato, cria backup pre-deploy e valida saude, smoke, certificacao e `/ready`.
- `/ready` deve corresponder ao SHA, dataset e revisao Alembic ativos; `/health` isolado nao comprova certificacao.

Detalhes em `docs/deployment/oci-staging-runbook.md`, `docs/deployment/oci-execution-index.md` e `docs/REAL_DATA_CERTIFICATION_RUNBOOK.md`.

## Funcionalidades e baseline de produção

A baseline confirmada em produção nesta revisão é a **PR #567** (Fase 2) no SHA `666b5d8e`. A branch local `stable-15jun` é a base de desenvolvimento e validação. A revisão canônica de banco está na migration `20261114_perf_query_indexes` (72 migrações lineares aplicadas). Consulte [`docs/ROADMAP.md`](docs/ROADMAP.md) para o histórico das entregas.

### Funcionalidades Implementadas e Ativas

- **Otimização Global de Performance de Consultas, I/O e Índices:** Eliminação de N+1 em performance e no loop diário de TWR (`silent_price_coverage_service.py`), unificação de metadados em batch em `portfolio_service.py`, reuso de proventos canônicos em posições, carga de snapshots limitada a 366 dias em KPIs, query condicional e escopada para ativos encerrados, bulk upsert nativo com `pg_insert` em metas de alocação e snapshots de classe (buffer de 100 itens), bulk upsert em lotes de snapshots TWR consolidados em `portfolio_snapshot_twr_components.py`, coalescência transacional única em `/summary` para valoração de posições, PnL realizado e títulos de renda fixa, alinhamento funcional de índices com `func.lower(Asset.ticker)` e eliminação de funções em colunas indexadas, além da criação e governança de índices relacionais e compostos na revisão Alembic `20261114_perf_query_indexes` (`idx_txn_portfolio_ticker`, `idx_assets_lower_ticker`, `ix_portfolio_positions_asset_id`, `ix_corporate_events_portfolio_id`, `ix_corp_event_destination_leg_event`).
- **Higiene de Rotas REST, Modernização e Resiliência de Frontend:** Eliminação da rota duplicada de IRPF em `main.py`, unificando a superfície pública em `/api/v1/portfolios/{portfolio_id}/irpf`, alinhamento do smoke test `test_ready_http_smoke.py`, eliminação de `datetime.utcnow()` depreciado em `ticker_change_processor.py`, injeção canônica de `Clock` em `goals_service.py`, configuração de loop scope no `pytest.ini`, eliminação de avisos assíncronos no Vitest (`AddTransactionModal.test.tsx`) e calibração de `gcTime` e `refetchOnWindowFocus: false` no QueryClient do TanStack Query v5.

- **Motor de Análise (#360) e Camada de IA (#361):** Análise determinística de diversificação patrimonial e concentração de ativos combinada com geração de resumos executivos e diagnósticos explicativos em linguagem natural (`frontend/src/pages/AnalisePage.tsx`).
- **Autenticação Google OAuth 2.0 & MFA TOTP (#97):** Login federado com Google e proteção com segundo fator (TOTP) integrados no fluxo de autenticação e no schema de banco.
- **Gaveta Consolidada de Detalhe de Ativo (#58 / #351):** `AssetDetailDrawer.tsx` com visualização detalhada em abas dinâmicas: visão geral, múltiplos fundamentalistas adaptados por classe (Ações, FIIs, BDRs, ETFs, Tesouro), histórico de cotações e proventos.
- **Suite Completa de Ferramentas (#359, #518, #521, #532):** Calculadora de aportes, Simulador de Renda Fixa, Comparador de Ativos, Análise Individual de Ativos e Carteiras Recomendadas por IA com simulador de alocação de capital.
- **Central de Ajuda e Assistente Documental com IA (#517, #526, #528):** `/carteira/ajuda` com busca rápida, atalhos dinâmicos de navegação no sistema e assistente em IA treinado exclusivamente no corpus funcional de `backend/help_docs/` com zero exposição de dados de custódia.
- **Evolução Patrimonial Contínua e Ponto em Tempo Real (#533):** Snapshots diários cobrindo fins de semana e feriados somados a ponto intradiário de alinhamento em tempo real no gráfico do Dashboard com cotações do pregão corrente.
- **Extrato Transacional com Alta Precisão e Usabilidade (#532, #543):** Modal de transações com máscara monetária decimal da direita para a esquerda (padrão Real BRL), suporte a operações a custo zero (R$ 0,00) para bonificações/doações, e filtro temporal dinâmico por período.
- **Unificação de Ações Fracionárias B3 (#524, #529):** Normalização contábil automática de ativos fracionários da B3 (descontinuação do sufixo `F` e unificação transparente no lote padrão `PETR4F` $\rightarrow$ `PETR4`).
- **Governança do Scheduler e Painel SuperAdmin (#501, #520):** Painel administrativo com monitoramento em tempo real de 12 tarefas agendadas, capacidade de disparo manual sob demanda e histórico detalhado de execuções com logs de duração e status.
- **Purga de Entidades Sintéticas (#525, #531):** Migrações para saneamento definitivo de contas e ativos sintéticos de certificação do banco de dados de produção.
- **Catálogo e Cotações Internacionais (`366ae927`):** Suporte nativo a Stocks e ETFs globais no bootstrap de dados e séries históricas consolidados via PTAX oficial.
- **Tabela Oficial de Proventos (`dea616ee`) e Alertas no Navegador:** Detalhamento de proventos com tipo de provento, data-com, data de pagamento e valor unitário líquido, com notificação matinal automática por e-mail no dia do pagamento e **notificações nativas no navegador (opt-in)** em `/carteira/proventos` (disparadas 1x/dia em fuso local para pagamentos do dia ou próximos 3 dias e datas-ex hoje/amanhã quando a página de Proventos ou o Calendário está aberto).
- **Taxonomia Canônica de Renda Fixa (#355):** Normalização fiscal automática derivada do tipo de produto, títulos com emissores integrados e liquidez diária.

### Mapeamento de Oportunidades de Melhoria

O diagnostico de 29/10/2026 e uma fotografia historica, nao um inventario confirmado do backlog atual. Consulte o relatorio [`docs/DIAGNOSTICO_OPORTUNIDADES_MELHORIA.md`](docs/DIAGNOSTICO_OPORTUNIDADES_MELHORIA.md). O documento mapeia 19 oportunidades técnicas estruturadas por prioridade (P1 a P3), cobrindo integridade contábil, ampliação do `PortfolioAccessContext`, governança de branches e otimizações de performance.

## Agent Skills versionadas

Instruções operacionais para agentes vivem em `.agents/skills` e devem ser
atualizadas no mesmo bloco que alterar um contrato correspondente:

- `sgi-development` — branch, governança, Architecture Doctor e testes;
- `sgi-financial-data` — ledger, projeções e writes financeiros;
- `sgi-market-data` — providers, provenance, seeds e eventos corporativos;
- `sgi-certification` — identidade, `/ready`, promoção e revogação.

As skills orientam a leitura dos contratos vivos; não substituem Issues,
runbooks, testes ou autorização explícita para operações destrutivas/escritas.

## Ambientes

- Desenvolvimento e Staging: OCI (`sgi-staging-a1-01`, `https://sgi-staging.lfconsultoria.dpdns.org`), branch `stable-15jun`, ambiente oficial de desenvolvimento e validacao (ambiente local Windows/Docker descontinuado).
- Producao: OCI (`sgi-prod-a1-01`, `https://sgi.lfconsultoria.dpdns.org`), branch `main`, atualizacao automatica pelo GitHub Actions apos PR validado em Staging e CI aprovado.

Deploy normal nao e feito manualmente por SSH. A identidade produtiva e a certificacao sao verificadas para o SHA exato do release; consulte o indice operacional OCI.

## Arquitetura financeira canônica

```text
bootstrap / sincronizadores explicitamente autorizados
        ↓
assets + asset_prices + rate_history + fx_rates
asset_dividends + corporate_events
        ↓
transactions
        ↓
projeções canônicas de posição, custo e resultado
        ↓
valuation dedicado por classe
        ↓
PortfolioSnapshot + PortfolioClassSnapshot
        ↓
summary.v2 + rentabilidade.v2 + leitores históricos
        ↓
Resumo / Patrimônio / Rentabilidade / Proventos / IRPF
```

Princípios obrigatórios:

- runtime financeiro DB-first;
- provider não participa de GET/cálculo financeiro;
- ausência não vira zero, câmbio fixo ou preço inventado;
- dados externos são persistidos antes de entrar em contratos financeiros;
- `transactions` é a fonte canônica do lifecycle, inclusive Renda Fixa e Tesouro;
- Proventos pertencem ao ativo em `asset_dividends`;
- o seed isolado de Proventos publica o contrato `pre-prod-dividends-seed.v2`; direitos de carteira são calculados sob demanda a partir das posições históricas, sem materialização por carteira;
- eventos corporativos pertencem ao ativo em `corporate_events`;
- rebuilds e seeds são operações explícitas e auditáveis.

## Estado funcional resumido

| Domínio | Estado em 01/11/2026 |
|---|---|
| Autenticação/Core | funcional com Google OAuth 2.0 e MFA TOTP (#97) |
| Carteiras/Transações | canônico e certificado sinteticamente |
| CSV | certificado |
| Patrimônio/Resumo | reconciliado em carteira assistida |
| Snapshots | rebuild/replay certificados com writer único canônico |
| Rentabilidade | TWR dedicado de Tesouro e Renda Fixa disponível; lacunas permanecem explícitas |
| Tesouro | valuation DB-first, snapshots dedicados e eventos monetários consumidos uma vez |
| Renda Fixa | lifecycle transaction-derived, taxonomia canônica unificada (#355) e TWR dedicado |
| Proventos | tabela oficial com tipo, data com/pag e valor unitário (`dea616ee`); `pre-prod-dividends-seed.v2` asset-based; direitos calculados sob demanda |
| Eventos corporativos | sem `UNRECONCILED` material; KLBN11 em `CONFLICT` revisável |
| IRPF | funcional para classes suportadas |
| Metas | superfície básica funcional; desenho definitivo permanece #246 |
| Detalhe de ativo | implementado via `AssetDetailDrawer.tsx` (#58 / #351) |
| Analysis Engine | implementado (#360) |
| IA de Análise | implementada com síntese executiva em linguagem natural (`AnalisePage.tsx`) (#361) |
| Central de Ajuda & IA Documental | implementada com RAG funcional local e atalhos (`HelpPage.tsx`) (#517, #526, #528) |
| Suite de Ferramentas | Calculadoras (#359), Comparador (#518), Análise de Ativos (#521) e Carteiras Recomendadas por IA (#532) |
| Livro-Razão & Transações | Extrato com filtro por período, máscara R$ decimal invertida e suporte a custo 0,00 (#532, #543) |
| Evolução Patrimonial | Snapshots diários incluindo fins de semana e ponto intradiário em tempo real (#533) |
| Normalização B3 | Fracionários unificados ao lote padrão no backend e na UI (#524, #529) |
| Painel Scheduler | Monitoramento de 12 jobs, trigger manual e histórico de execuções (#501, #520) |
| Ativos Internacionais | catálogo e séries históricas integrados (`366ae927`) |

## Registro historico de backlog

- **Entregas pós-GO consolidadas:** #58, #351, #355, #359, #360, #361 e #97 estão implementadas na baseline sincronizada `stable-15jun` / `main`.
- **Issues fechadas:** #352 (seletor de tipo de ativo), #354 (alinhamento de senha), #363, #364, #365.
- **Oportunidades Técnicas Priorizadas:** O planejamento registrado em 29/10/2026 e uma fotografia historica, nao uma lista confirmada de Issues abertas [`docs/DIAGNOSTICO_OPORTUNIDADES_MELHORIA.md`](docs/DIAGNOSTICO_OPORTUNIDADES_MELHORIA.md) (19 oportunidades mapeadas).
- **Pendências específicas:** #149 permanece aberta para evidência de posição de custódia por carteira na manhã do pagamento e base tributável/IRRF por lote do Tesouro Direto. #284 registra o historico da implantacao OCI; OCI atualmente e producao.

## Comandos básicos

```bash
cp .env.example .env
docker compose up -d --build
```

### Backend (Ambiente Local / `.venv`)

```powershell
cd backend
# Linting canônico (Flake8 com parâmetros oficiais de CI)
..\.venv\Scripts\python.exe -m flake8 app --max-line-length=120 --extend-ignore=E501,E221 --per-file-ignores="app/models/*.py:F821,F401" --jobs=1
# Verificação estrita de tipagem (Mypy)
..\.venv\Scripts\python.exe -m mypy app
# Validador de invariantes arquiteturais (Architecture Doctor)
..\.venv\Scripts\python.exe -m app.doctor --all-static --format json
# Validação de compilação
..\.venv\Scripts\python.exe -m compileall -q app tests
# Suíte de testes automatizados
..\.venv\Scripts\python.exe -m pytest tests/ -q
```

> **Nota sobre o Ruff:** O Ruff está instalado no ambiente e configurado como target opcional no `Makefile`, porém não possui `ruff.toml` dedicado no backend. O linter canônico do projeto é o **Flake8** com as diretivas acima.

### Frontend (Ambiente Local / Node.js 22+)

```powershell
cd frontend
npm run typecheck
npm run lint
npm test -- run
npm run build
```

### Gate assistido

```powershell
docker compose run --rm backend python -m app.cli.user_test_readiness
```

## Documentação canônica

- [`docs/DOCUMENTACAO_DO_SISTEMA.md`](docs/DOCUMENTACAO_DO_SISTEMA.md) — Manual unificado do sistema;
- [`docs/ROADMAP.md`](docs/ROADMAP.md) — Próximas atividades confirmadas e decisões vigentes;
- [`docs/DIAGNOSTICO_OPORTUNIDADES_MELHORIA.md`](docs/DIAGNOSTICO_OPORTUNIDADES_MELHORIA.md) — Diagnóstico histórico de 29/10/2026;
- [`backend/README.md`](backend/README.md) — Guia técnico e arquitetural do backend FastAPI;
- [`frontend/README.md`](frontend/README.md) — Guia técnico e arquitetural do frontend React 19;
- [`docs/architecture.md`](docs/architecture.md) — Arquitetura de domínios e contratos financeiros;
- [`ROADMAP.md`](ROADMAP.md) — Planejamento de entregas e reconciliação de marcos;
- [`CHANGELOG.md`](CHANGELOG.md) — Histórico de mudanças;
- [`docs/BOOTSTRAP_DATA_FLOW.md`](docs/BOOTSTRAP_DATA_FLOW.md) — Fluxo de inicialização e dados;
- [`docs/REAL_DATA_CERTIFICATION_RUNBOOK.md`](docs/REAL_DATA_CERTIFICATION_RUNBOOK.md) — Certificação para dados reais;
- [`docs/DEVELOPMENT_BASELINE_2026-10-16.md`](docs/DEVELOPMENT_BASELINE_2026-10-16.md) — Registro histórico da baseline anterior.
