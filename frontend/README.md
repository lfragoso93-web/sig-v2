# SGI v2 — Frontend (React 19 Core)

Guia técnico, arquitetural e operacional do frontend do **SGI v2 (Sistema de Gestão de Investimentos)**.

> **Documentação Central do Sistema:** Consulte [`docs/DOCUMENTACAO_DO_SISTEMA.md`](../docs/DOCUMENTACAO_DO_SISTEMA.md).
> **Relatório Oficial de Oportunidades de Melhoria:** Consulte [`docs/DIAGNOSTICO_OPORTUNIDADES_MELHORIA.md`](../docs/DIAGNOSTICO_OPORTUNIDADES_MELHORIA.md).
>
> ⚠️ **Regra Obrigatória de Documentação Contínua e Viva:** A cada nova instrução, página, componente, hook ou melhoria de UX no frontend, **toda a documentação afetada DEVE ser atualizada obrigatoriamente no mesmo bloco de trabalho** (incluindo `README.md`, `frontend/README.md`, `docs/DOCUMENTACAO_DO_SISTEMA.md` e `docs/ROADMAP.md`).

---

## 1. Visão Geral da Arquitetura

O frontend do SGI v2 é uma aplicação Single Page Application (SPA) moderna, determinística e altamente responsiva construída com a stack contemporânea:
- **Framework & Runtime:** **React 19** (`^19.3.1`) com **React DOM 19**
- **Tipagem Estrita:** **TypeScript 6** (`^6.0.3`)
- **Build Tool & Bundler:** **Vite 8** (`^8.4.0`)
- **Design System & Estilização:** **Tailwind CSS v4** (`^4.3.4`) com suporte unificado a Dark/Light mode
- **Gerenciamento de Estado de Servidor:** **TanStack Query v5** (`^5.108.4`)
- **Gerenciamento de Estado Global:** **Zustand 5** (`^5.1.0`)
- **Roteamento:** **React Router 7** (`^7.18.7`)
- **Formulários & Schemas:** **React Hook Form 7** (`^7.91.0`) e validação estrita com **Zod 4** (`^4.5.4`)
- **Gráficos e Visualizações:** **Recharts 3** (`^3.11.1`)
- **Ícones:** **Lucide React** (`^1.79.0`)
- **Suíte de Testes:** **Vitest 5** (`^5.1.1`) com Testing Library e JSDOM 31 (`^31.0.0`)

---

## 2. Estrutura de Diretórios e Componentes

```text
frontend/
├── src/
│   ├── api/                # Clientes Axios tipados e endpoints por domínio
│   ├── components/         # Componentes visuais reutilizáveis
│   │   ├── auth/           # Formulários de login, MFA, aceite de termos (EULA)
│   │   ├── charts/         # Gráficos Recharts (alocação, patrimônio, proventos)
│   │   ├── layout/         # Header, Sidebar, AppLayout e casca de navegação
│   │   ├── portfolio/      # Componentes de carteira, tabelas e AssetDetailDrawer
│   │   ├── proventos/      # Tabela oficial de proventos e calendário de proventos
│   │   └── ui/             # Botões, modais, caixas de diálogo, badges e inputs
│   ├── hooks/              # Custom hooks desacoplados (TanStack Query e UI)
│   ├── pages/              # Páginas e views roteadas da aplicação
│   │   ├── AnalisePage.tsx               # Análise de carteira com IA e diagnóstico de risco
│   │   ├── AssetAnalysisPage.tsx         # Análise individual aprofundada de ativos por ticker
│   │   ├── AssetComparisonPage.tsx       # Comparador simultâneo de múltiplos ativos lado a lado
│   │   ├── CarteirasRecomendadasPage.tsx # Carteiras recomendadas institucionais com IA e simulação
│   │   ├── FixedIncomeCalculatorPage.tsx # Simulador e comparador de títulos de Renda Fixa
│   │   ├── HelpPage.tsx                  # Central de Ajuda com busca e Assistente Documental com IA
│   │   ├── IncomeCalculatorPage.tsx      # Calculadora de aportes e rendimentos futuros
│   │   ├── IrpfPage.tsx                  # Módulo e relatório anual de IRPF
│   │   ├── Landing.tsx                   # Landing Page pública institucional e responsiva
│   │   ├── PatrimonioPage.tsx            # Alocação patrimonial por classes e produtos
│   │   ├── ProventosPage.tsx             # Linha do tempo e tabela oficial de dividendos/JCP
│   │   ├── RentabilidadePage.tsx         # Análise de retorno TWR, MWR e benchmarks
│   │   ├── ResumePage.tsx                # Dashboard com KPIs e evolução patrimonial contínua (períodos diários 7d/15d/30d e mensais)
│   │   └── Transacoes.tsx                # Extrato com filtros temporais e máscara monetária R$
│   ├── router/             # Definição canônica de rotas e redirecionamentos (/carteira/*)
│   ├── store/              # Stores globais Zustand (sessão, carteira ativa, preferências)
│   └── utils/              # Formatadores de moeda (BRL/USD), datas (date-fns) e percentuais
├── dist/                   # Bundles de produção compilados
├── index.html              # HTML base da SPA
├── package.json            # Dependências oficiais e scripts de automação
├── tsconfig.json           # Configurações do compilador TypeScript
├── vite.config.ts          # Configuração de build e plugins do Vite 8
└── vitest.config.ts        # Configuração do executor de testes Vitest
```

---

## 3. Funcionalidades de Destaque

### 3.1 Motor de Análise e Camada de IA (`AnalisePage.tsx`)
- Implementa a interface corporativa de diagnóstico patrimonial integrando o motor determinístico de análise (#360) e os insights explicativos de Inteligência Artificial (#361) em três escopos: **Carteira Completa**, **Análise por Classe** e **Análise por Ativo**.
- Exibe métricas de diversificação, concentração de ativos, risco-retorno versus benchmarks, simulações de aporte com cotações reais do banco (ou badge explícito de cotação indisponível), múltiplos fundamentalistas em cache e confronto com relatórios gerenciais CVM/B3 (Fundos.NET PDF e ITR/DFP/FRE) sem delegar cálculos matemáticos à IA.
- **Gestão Administrativa de LLMs (`LlmConfigPanel.tsx` em `AdminPanel.tsx`):** Em *Configurações do Sistema*, o SuperAdmin visualiza os provedores LLM disponíveis (Gemini, Groq, OpenAI, OpenRouter ou Somente Determinístico), escolhe o provedor/modelo ativo, abre a caixa inline para inserir/remover a API Key criptografada e testa a conexão em tempo real.

### 3.1.1 Rentabilidade Diária e Mensal (`RentabilidadePage.tsx` e `RentabilidadeChart.tsx`)
- Suporta janelas diárias (`7d`, `15d`, `30d`) com gráfico e tabela diária comparativa contra CDI e IBOV (indicando IPCA como mensal), aportes/resgates líquidos, proventos do dia, badges de qualidade (`Parcial`/`Estimado`) e filtro para ocultar fins de semana sem movimentação, preservando integralmente as janelas mensais (`6m`, `12m`, `24m`, `all`).

### 3.2 Gaveta Consolidada de Detalhe do Ativo (`AssetDetailDrawer.tsx`)
- Drawer lateral completo para visualização aprofundada de qualquer ativo sob custódia (#58 / #351).
- Estruturado em abas dinâmicas: Visão Geral, Indicadores Fundamentalistas por classe (adaptados para Ações, FIIs, BDRs, ETFs e Tesouro), Histórico de Cotações com períodos selecionáveis, Proventos Canônicos e Eventos Corporativos.

### 3.3 Simuladores e Calculadoras Financeiras (`IncomeCalculatorPage.tsx` e `FixedIncomeCalculatorPage.tsx`)
- **Calculadora de Rendimentos:** Simulação de aportes periódicos, juros compostos e projeção de renda passiva.
- **Simulador de Renda Fixa:** Comparação lado a lado entre títulos (CDB, LCI, LCA, CRI, CRA, Debêntures e Tesouro) com aplicação automática da tabela regressiva ou isenção fiscal conforme a taxonomia canônica. Operam em memória, sem persistir dados na carteira.

### 3.4 Tabela Oficial de Proventos, Calendário e Previsão 12m (`components/proventos/`)
- Apresenta os eventos monetários com detalhamento de tipo (Dividendo, JCP, Rendimento), Data COM (corte), Data de Pagamento e Valor Unitário líquido, consumindo o contrato canônico `pre-prod-dividends-seed.v2` com direitos calculados sob demanda.
- Na aba **Calendário & Previsão 12m** (`ProventosCalendarForecastSection.tsx`), exibe gráfico empilhado de renda passiva projetada para os próximos 12 meses (Confirmado vs. Projetado), barra de progresso para meta de renda passiva mensal, calendário de próximos pagamentos confirmados e ranking dos principais pagadores projetados.

### 3.5 Hierarquia Canônica de Roteamento (`/carteira/*`)
- A navegação unificada é centralizada sob a raiz canônica `/carteira/*` (definida em `src/router/portfolioRoutes.ts`).
- Rotas históricas (`/metas`, `/irpf`) possuem redirecionamento automático permanente.
- Acesso condicionado à autenticação prévia com suporte a Google OAuth 2.0 e MFA TOTP (#97).

---

### 3.6 Suite de Ferramentas Avançadas e IA
- **Comparador de Ativos (`AssetComparisonPage.tsx`):** Permite selecionar e comparar de 2 a 6 ativos de diferentes classes lado a lado na aba **Tabela Comparativa** e alternar para a aba **Análise Comparativa por IA** (ranking determinístico + destaques por critério + síntese fundamentada pelo LLM ativo).
- **Análise Individual de Ativos (`AssetAnalysisPage.tsx`):** Deep dive com gráficos de cotação temporal, dividendos históricos, múltiplos de mercado, diagnóstico estruturado por IA (Leitura de Valuation, Perfil/Aderência e Confronto com Relatórios Gerenciais CVM/B3) e caixa interativa **"Perguntar à IA sobre o ativo"**.
- **Carteiras Recomendadas por IA (`CarteirasRecomendadasPage.tsx`):** Três teses estratégicas (Patrimônio, Proventos e Performance) com simulador de aportes para cálculo automático de quantidades a adquirir.
- **Central de Ajuda e Assistente Documental (`HelpPage.tsx`):** Assistente com RAG funcional local, busca por tópicos e atalhos dinâmicos de navegação no sistema.

### 3.7 Experiência do Livro-Razão e Evolução Patrimonial
- **Máscara Monetária Decimal Invertida:** Inclusão de valores no padrão bancário brasileiro (preenchimento da direita para a esquerda em R$) no `AddTransactionModal.tsx`.
- **Suporte a Lançamentos a Custo R$ 0,00:** Suporte contábil a bonificações de ações e doações.
- **Filtro Temporal no Extrato:** Seleção por período contábil no histórico de transações.
- **Seleção Múltipla e Exclusão em Lote:** Checkboxes individuais/por página e ação direta "Excluir grupo" em `Transacoes.tsx` para limpeza instantânea de uma classe ou seleção de transações em uma única requisição.
- **Evolução Patrimonial Contínua:** Ponto intradiário em tempo real combinando o fechamento histórico a cotações ao vivo no `ResumePage.tsx`.
- **Extrato Executivo Mensal em PDF (`MonthlyReportModal.tsx`):** Botão direto no Dashboard Resumo para seleção de mês/ano e download do relatório consolidado mensal em PDF.
- **Simulador de Rebalanceamento Tributariamente Inteligente (`TaxRebalanceSimulator.tsx`):** Integrado à página de Metas (`MetasPage.tsx`) para simular aportes e vendas com eficiência fiscal (tax-loss harvesting e franquias mensais de R$ 20k em Ações e R$ 35k em Cripto).

### 3.8 Painel de Eventos Corporativos e Leilão de Frações (`PendingCorporateFractionsPanel.tsx`)
- Histórico de eventos corporativos aplicados aos ativos da carteira (grupamentos, desdobramentos, bonificações) na página de Patrimônio.
- Rastreamento explícito do status de liquidação de resíduos fracionários: exibe valor creditado em conta com indicação de liquidação (`R$ X,XX (Leilão liquidado)`) ou status `A confirmar (Aguardando leilão)` sem inferência de valor prévio.

### 3.9 Padronização de Cache (`TanStack Query`), Tipagem Estrita e Acessibilidade (`Modal.tsx`)
- Todos os hooks de consulta de mercado e carteira — incluindo `useTreasury`, `useTreasuryPrice`, `useTesouroSearch`, `useTickerQuote` e `useTickerSuggest` (com `useDebouncedValue` e cancelamento via `AbortSignal`) — operam padronizados sobre `@tanstack/react-query`.
- O componente base `Modal.tsx` implementa *focus trap* (`Tab`/`Shift+Tab`), tecla `Escape` e restauração automática de foco ao fechar (`Modal.test.tsx`).
- Eliminados 100% dos usos explícitos de `any` em código de produção e temporizadores globais em `window` nos painéis administrativos (`AdminPanel`, `BackupPanel`, `ProviderConfigPanel`, `BootstrapPanel`, `AuditLogsPanel`), gráficos (`RentabilidadeChart`, `TransactionsBarChart`), tabelas (`PositionTable`), `AddTransactionModal` e `MetasPage`, padronizando o tratamento de erros via `getApiErrorMessage`.

---

## 4. Comandos de Desenvolvimento e Validação Local

Todas as rotinas do frontend utilizam Node.js 22+ e npm:

### 4.1 Iniciar Servidor de Desenvolvimento Local

```powershell
cd frontend
npm run dev
```

Inicia o servidor Vite na porta `5173` com Hot Module Replacement (HMR).

### 4.2 Verificação Estrita de Tipagem (TypeScript)

```powershell
cd frontend
npm run typecheck
```

Executa `tsc --noEmit` sobre toda a base. O código deve compilar com **zero erros**.

### 4.3 Padronização de Código e Linting (ESLint)

```powershell
cd frontend
npm run lint
```

Executa `eslint . --max-warnings 0`. A base opera com tolerância zero a warnings ou regras desabilitadas.

### 4.4 Execução da Suíte de Testes (Vitest)

```powershell
# Executar toda a suíte de testes unitários e de componentes
cd frontend
npm test -- run

# Executar com relatório de cobertura de código
cd frontend
npm run test:coverage

# Executar em modo interativo de observação
cd frontend
npm run test:watch
```

A suíte possui 65 arquivos de teste e 258 testes automatizados, rodando 100% offline via JSDOM.

### 4.5 Build de Produção

```powershell
cd frontend
npm run build
```

Compila os assets estáticos minificados em `frontend/dist/` e executa o script de validação de bundle.

### 4.6 Auditoria de Dependências de Segurança

Remediação Semgrep OSS (01/12/2026): `frontend/nginx.conf` substitui `proxy_set_header Host $host;` por `proxy_set_header Host $proxy_host;` nos blocos de proxy reverso `/api/` e `/health` para evitar propagação de cabeçalho `Host` controlado pelo cliente (`nginx.security.request-host-used`), mantendo o comportamento determinístico na rede interna Docker.

Consolidação Dependabot (01/12/2026): runtime web elevado para `nginx:1.31.0-alpine` (PR #618), atualização de `lucide-react ^1.83.0` (#622), `@hookform/resolvers ^7.0.9` (#624), `vitest` + `@vitest/coverage-v8 ^5.1.2` (#621/#623), `jsdom ^31.0.1` (#626) e override `minimatch 11.0.8` (corrigindo alertas Dependabot HIGH #97 / `CVE-2026-140008` e MEDIUM #98 / `CVE-2026-140006`).

Hardening Fase 1 (01/12/2026): `frontend/nginx.conf` passa a emitir `Strict-Transport-Security` e `Content-Security-Policy` sem `unsafe-eval` tanto no bloco raiz quanto em `/index.html`, com permissões explícitas para Fontshare, Google Fonts e ícones Brapi; quando `VITE_API_URL` define uma origem cross-origin, `frontend/Dockerfile` inclui essa origem exata no `connect-src` da CSP. `frontend/Dockerfile` remove `setcap` do binário Nginx (que gera `EPERM` sob `cap_drop: ALL` + `no-new-privileges:true`), habilitando o bind na porta 80 pelo usuário não-root via `sysctls: net.ipv4.ip_unprivileged_port_start=80` em `docker-compose.yml` e `docker-compose.oci.yml`. O CI valida o runtime do container Nginx endurecido e o `security-deep-scan.yml` passa a auditar semanalmente a imagem `frontend` (Trivy) e `audit-ci`.

Baseline de 01/12/2026: atualização do runtime web para `nginx:1.30.8-alpine` (correção de `CVE-2026-132779`, alerta Trivy #445) e consolidação dos PRs Dependabot #609 (`eslint ^10.16.0`) e #612 (`cross-spawn 7.1.2`, correção do alerta Dependabot CRITICAL #96 / `CVE-2026-137199`).

Baseline de 30/11/2026: consolidação dos PRs Dependabot #599, #600, #606, #607 e #608 com `react-router-dom ^7.18.7`, `@types/react ^19.3.3`, `@tanstack/react-query ^5.108.4`, `recharts ^3.11.1`, `vite ^8.4.0`, `autoprefixer ^10.7.0`, `postcss ^8.5.33` e `typescript-eslint ^8.74.0` (0 vulnerabilidades no `npm audit`).

Baseline de 24/11/2026: `lucide-react ^1.77.0`, `zustand ^5.1.0`, `@tailwindcss/vite ^4.3.5`, `vitest`/`@vitest/coverage-v8 ^5.1.1`, `eslint ^10.15.0` e `typescript-eslint ^8.73.0`, consolidando os PRs Dependabot #584, #585, #588, #590 e #593. O alinhamento Vitest/Coverage evita peer dependency divergente. O runtime usa `nginx:1.30.7-alpine`; o gate Trivy da imagem permanece obrigatório antes de release.

```powershell
cd frontend
npx audit-ci
```

---

## 5. Referências e Documentos Correlatos

- [`docs/DOCUMENTACAO_DO_SISTEMA.md`](../docs/DOCUMENTACAO_DO_SISTEMA.md) — Manual unificado do sistema.
- [`docs/DIAGNOSTICO_OPORTUNIDADES_MELHORIA.md`](../docs/DIAGNOSTICO_OPORTUNIDADES_MELHORIA.md) — Diagnóstico detalhado de melhorias.
- [`docs/portfolio-route-hierarchy.md`](../docs/portfolio-route-hierarchy.md) — Especificação detalhada da malha de rotas.
- [`docs/TOOLS_CALCULATORS.md`](../docs/TOOLS_CALCULATORS.md) — Fórmulas e taxonomia fiscal das calculadoras.
