# Estratégia Futura: Monetização (Gratuito vs. Pro) & Open Finance

> Documentado em 15/12/2026 como referência estratégica para fases futuras do SGI v2 (pós-entrega das novidades de produto de alto valor).

## 1. Estrutura de Custos do SGI v2

Graças à arquitetura **DB-first** (cotações, proventos, eventos corporativos e fundamentos coletados uma única vez para o catálogo global), o custo marginal por usuário gratuito é próximo de zero.

### 1.1 Custos Fixos Mensais (Operação Sem Open Finance)
- **Infraestrutura (Produção + Staging)**: OCI Ampere A1 (4 OCPUs / 24 GB RAM / 140 GB disco no Always Free / PAYG) — **R\$ 0/mês** até a escala exigir expansão (~R\$ 220–240/mês por bloco adicional de 4 OCPUs / 24 GB RAM).
- **DNS, TLS, WAF, Tunnel, Uptime e CI/CD**: Cloudflare Free + GitHub Actions — **R\$ 0/mês**.
- **Domínio próprio `.com.br`**: ~R\$ 40/ano (**~R\$ 3,30/mês**), recomendado antes do lançamento comercial.
- **Dados de Mercado Brasil**: B3 COTAHIST + BCB/PTAX + Tesouro Transparente (grátis) + **BRAPI Pro** (**R\$ 139,99/mês** ou ~R\$ 116,66/mês no anual para 500k req/mês, histórico >10 anos e fundamentos trimestrais).
- **E-mail Transacional**: Brevo Free (300/dia = 9.000/mês) — **R\$ 0/mês** inicialmente.
- **Subtotal fixo inicial**: **R\$ 0 a ~R\$ 150/mês**.

### 1.2 Custos Variáveis por Assinante Pago
- **IA / LLM (modelos Flash/mini com cache Redis + cota mensal)**: **< R\$ 2,00/usuário Pro/mês**.
- **Gateway de Pagamento (Asaas / Stripe)**: Pix ~R\$ 0,99–1,99 fixo ou ~1%; Cartão ~3,99% + R\$ 0,39.
- **Impostos**: validar CNAE de licenciamento de software (Simples Nacional Anexo III/V: 6%–15,5%).

### 1.3 Open Finance Brasil (Agregadores Regulados — Pluggy / Belvo)
- **Cadastro direto por usuário no Open Finance Brasil (Bacen)**: inviável (exige instituição regulada pelo Bacen, Diretório Central, mTLS/FAPI e certificação OpenID).
- **Modelo BYOK (usuário cria conta gratuita no Meu Pluggy)**: descartado para produto comercial (viola ToS comercial do tier gratuito, limita a 5 conexões com sync 1x/24h e gera alta fricção de UX).
- **Modelo Multi-Tenant Comercial (Pluggy Connect Widget)**:
  - Mensalidade mínima comercial da Pluggy para Produto Dados: a partir de **R\$ 2.500/mês** (franquia inicial de conexões ativas + excedente por conexão).
  - **Ponto de equilíbrio do Open Finance**: ~100–120 assinantes no tier Ultra (ou pré-venda anual), motivo pelo qual o Open Finance fica planejado exclusivamente para a **Fase 2 (pós-tração)**, nunca no Dia 1.
  - **Arquitetura obrigatória quando implementado**: nunca gravar direto em `transactions`; usar tabela intermediária de staging (`open_finance_pending_events` — Inbox de Reconciliação) com deduplicação contra B3/Notas e escrita via `TransactionWriteService` + `portfolio_snapshot_rebuild_queue`, preservando 100% os invariantes DB-first.

---

## 2. Matriz Planejada: Gratuito vs. Pro (Fase 1) vs. Ultra (Fase 2)

| Funcionalidade | Gratuito (Free) | SGI Pro (~R\$ 19,90/mês) | SGI Ultra (~R\$ 34,90–39,90/mês) |
|---|---|---|---|
| Catálogo público `/ativos` | Completo (sem IA) | Completo | Completo |
| Carteiras (Portfólios) | 1 carteira | Ilimitadas | Ilimitadas |
| Ativos ativos / Transações | Até 15–20 ativos | Ilimitado | Ilimitado |
| Lançamento manual + CSV simples | Sim | Sim | Sim |
| Importação B3 (XLSX/PDF) + Notas Sinacor | Degustação (1–2/mês) | Ilimitado | Ilimitado |
| Rentabilidade TWR vs. Benchmarks | Últimos 12 meses | Histórico completo + Diário + Exportação | Completo |
| IRPF (Bens, Ganhos, Isenção R\$ 20k) | Resumo na tela | Relatório completo + PDF/CSV + Resumo IA | Completo |
| Ferramentas & Comparador | Calculadoras + até 2 ativos | Comparador até 5 ativos + IA Comparativa | Completo |
| IA (Carteira, Ativos, CVM/B3, Simulador) | Degustação / Determinístico | IA Completa (cota mensal controlada) | IA Completa |
| Relatório Mensal PDF & Alertas | Não | Sim | Sim |
| Open Finance / Sync Automático (Pluggy) | Não | Não | Sim + Inbox de Reconciliação |

---

## 3. Escopo Técnico Quando Iniciar a Fase 1 (Monetização)
1. Modelo de assinaturas (`plan_tier`, `plan_expires_at`, `usage_quotas`) via migration Alembic.
2. Feature gating centralizado no backend (`app/core/entitlements.py` com dependências FastAPI `require_feature` / `check_quota`).
3. Checkout & webhooks assinados (Asaas ou Stripe) + portal de assinatura em `Configuracoes.tsx` e página `/planos`.
