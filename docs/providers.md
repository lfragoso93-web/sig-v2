# Provedores e fontes de dados

> Última atualização: 08/12/2026

Este documento descreve a política de uso de fontes externas sem transformar provedores em dependência direta das telas.

---

## Princípio

As fontes externas alimentam o banco. As páginas e cálculos financeiros leem dados persistidos.

```text
Fonte externa
        ↓
Integração / sync
        ↓
Banco
        ↓
Snapshots e KPIs
```

---

## Papéis das fontes

| Papel | Uso |
|---|---|
| Fonte principal nacional | Ações, BDRs, ETFs nacionais, FIIs, proventos e cotações locais |
| Fonte internacional | Stocks e ETFs internacionais |
| Fallback internacional | Complemento quando a fonte internacional primária falha ou não cobre a janela |
| Fonte dedicada de Tesouro | Catálogo, preços atuais e histórico de Tesouro Direto |
| Fonte pública complementar | Fallback para alguns títulos ou indicadores quando a fonte dedicada não cobre |
| Fontes macroeconômicas | CDI, Selic, IPCA, IGP-M e câmbio |

### B3 Listed Companies

O adaptador `app.integrations.b3_listed_companies` consulta os endpoints
estruturados usados pelo portal público da B3. Para BDRs, `GetListedSupplementBDR`
fornece proventos e eventos do emissor; para ações nacionais,
`GetListedSupplementCompany` identifica o emissor e `GetListedCashDividends`
fornece as linhas paginadas. O adaptador valida emissor, paginação e datas,
decodifica a resposta JSON encapsulada observada no portal e mantém a proveniência
dos campos originais.

Para ações ON/PN, `typeStock` precisa corresponder à classe do ticker antes de
aceitar o evento. BRAPI e Yahoo não são misturados nem substituem uma resposta
oficial B3 válida para ativos listados. Estas rotas são um detalhe operacional
do portal e podem mudar sem contrato B2B estável; falhas devem permanecer
explícitas.

Para eventos corporativos, cada linha precisa pertencer ao ISIN do ativo; o
endpoint do emissor pode retornar classes diferentes. `factor` de bonificação
e desdobramento é percentual de aumento de ações e deve virar multiplicador
`1 + factor / 100`; grupamento já usa multiplicador direto. Subscrição é direito
e não aumenta a quantidade. `lastDatePrior` é o último dia com direito e não
substitui a data efetiva do primeiro pregão seguinte, que exige calendário B3.
Tipos sem regra de projeção e payloads inválidos falham fechados.

---

## Estratégia por classe

| Classe | Estratégia atual |
|---|---|
| Ação | Fonte principal nacional, histórico máximo quando disponível |
| ETF nacional | Fonte principal nacional, histórico máximo quando disponível |
| BDR | Fonte principal nacional, fallback controlado |
| FII | Rota dedicada, janela explícita quando a documentação não oferece histórico máximo |
| Stock | Fonte internacional, fallback controlado com histórico máximo |
| ETF internacional | Fonte internacional, fallback controlado com histórico máximo |
| Cripto | BRAPI principal; fallback historico Yahoo USD + PTAX documentado |
| Tesouro Direto | Serviço dedicado, fora do pipeline genérico |
| Renda Fixa | Motor interno, sem cotação externa genérica |

### Eventos monetários do Tesouro

O conjunto oficial `resgates-do-tesouro-direto` fornece pagamentos agregados de
cupons com título, vencimento, data de pagamento, PU, quantidade e valor. Ele
não fornece `record_date`, elegibilidade por carteira ou componente tributável
por unidade. A auditoria `treasury-cash-event-source-audit.v1` é somente leitura
e mantém `promotable_events=0` até existir essa evidência. O contrato detalhado
está em `docs/TREASURY_CASH_EVENT_SOURCE_AUDIT.md`.

---

## Histórico máximo

Quando a lacuna é de início de série, o sistema solicita o máximo histórico suportado pela fonte.

Exemplos de comportamento:

- fonte nacional com suporte a `range=max`;
- biblioteca internacional com `period=max`;
- rotas sem suporte documentado a histórico máximo permanecem com `startDate` e `endDate`.

Não usar datas artificiais muito antigas quando o provedor oferece uma opção de histórico máximo.

---

## Fallback

Fallback não deve ser automático para todos os casos. Ele precisa respeitar:

- tipo de ativo;
- fonte que já respondeu;
- status persistido;
- quantidade de tentativas;
- erro retornado;
- existência de histórico anterior.

Exemplo de regra:

```text
fonte principal retornou histórico válido, mas não anterior ao início real do ativo
        ↓
marcar HISTORY_START_EXHAUSTED
        ↓
não chamar fallback só para confirmar ausência antes do início real
```

---

## Metadados de provedor

Cada ativo pode persistir:

```text
provider
provider_symbol
provider_status
provider_last_sync_at
provider_last_error
provider_attempts
```

Esses campos reduzem:

- chamadas de descoberta repetidas;
- fallback desnecessário;
- histórico máximo baixado várias vezes;
- ruído em logs.

---

## Símbolo do provedor

`provider_symbol` pode diferir do ticker contábil.

Exemplos conceituais:

```text
Ticker contábil fracionário → ticker-base de preço
Nome completo de cripto     → código de mercado
Título de Tesouro           → slug canônico dedicado
```

O ticker original da transação deve ser preservado.

---

## Resiliência HTTP compartilhada

O módulo `app.integrations.http_resilience` padroniza a camada de chamadas externas assíncronas (`resilient_get` / `request_with_resilience`) nos adaptadores BCB, PTAX estrita, Finnhub, Alpha Vantage, Tiingo, CoinGecko, Tesouro Nacional e Calendário B3:

- **Retries com backoff exponencial** apenas para erros transitórios (`429`, `500`, `502`, `503`, `504`, `TimeoutException`, `ConnectError`, `RemoteProtocolError`), respeitando `Retry-After` limitado ao teto de backoff; respostas `4xx` definitivas (`400`, `401`, `403`, `404`, `422`) falham fechadas sem retry.
- **Circuit breaker leve por provedor** (`ProviderCircuitBreaker`): abre por cooldown temporário após falhas transitórias consecutivas e lança `ProviderCircuitOpenError` (subclasse de `httpx.TransportError`) para impedir cascatas, com sonda *half-open* automática após o cooldown.

---

## Status de provedor

| Status | Significado |
|---|---|
| `PENDING` | Ainda não sincronizado ou aguardando nova tentativa |
| `OK` | Última sincronização útil terminou sem erro |
| `FAILED` | Última tentativa falhou |
| `HISTORY_START_EXHAUSTED` | Provedor já entregou o máximo anterior disponível (preservado após syncs de cauda) |
| `HISTORY_END_UNAVAILABLE` | Sem novo fechamento disponível na data consultada; expirado automaticamente no dia operacional seguinte |

---

## Logs esperados

Logs devem priorizar resumo por ativo:

```text
ativo=X ranges=1 received=2000 inserted=120 source=principal symbol=X
```

Para preços rejeitados:

```text
precos rejeitados ticker=X quantidade=35 source=fallback intervalo=...
```

Evitar um warning por linha quando o problema é repetitivo.

---

## Pendências

- Provider router definitivo por capacidade.
- Fallback baseado em falhas recorrentes e cobertura real.
- Uso em lote da rota histórica quando a fonte suportar múltiplos símbolos.
- Roteamento definitivo de cripto após validação da cobertura atual.
- Consumo de Tesouro nos snapshots por meio do histórico dedicado.

A completude do historico de mercado e separada da elegibilidade para registrar uma operacao: compras/vendas manuais e CSV aceitam somente tickers CRIPTO ja presentes no catalogo persistido. Status de cobertura continuam explicitos para valuation e readiness.
