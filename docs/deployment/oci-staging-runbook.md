# SGI v2 — Ambiente de Staging na OCI (`stable-15jun`)

> Última atualização: 13/12/2026

> [!IMPORTANT]
> **Regra Obrigatória de Governança:** o ambiente local Windows/Docker foi descontinuado. Todo e qualquer desenvolvimento e validação devem ser feitos diretamente nesta máquina de **Staging OCI** (`sgi-staging-a1-01`, branch `stable-15jun`), utilizando um checkout de trabalho separado (ex.: `/home/ubuntu/work/sig-v2`) enquanto `/opt/sig-v2` permanece reservado ao runtime implantado pelo `Deploy to OCI Staging` (que também aborta caso detecte alterações não commitadas). Somente após validado em Staging a entrega é promovida para a máquina de produção (`sgi-prod-a1-01`) por meio de Pull Request para `main`.

O ambiente de **Staging** (`sgi-staging-a1-01`, acessível via alias SSH `sgi-staging`) replica a arquitetura de produção (ARM64, Docker Compose endurecido, Cloudflare Tunnel sem portas de aplicação abertas e réplica isolada do banco PostgreSQL) **100% dentro da camada OCI Always Free (custo zero)**. A mesma VM hospeda o **SGI** (`/opt/sig-v2`, `https://sgi-staging.lfconsultoria.dpdns.org`) e o **SGF** (`/opt/sgf`, branch `staging`, `https://sgf-staging.lfconsultoria.dpdns.org`, incluindo `portal/` e `console/`).

---

## 1. Inventário Always Free (Produção + Staging)

| Recurso | Produção (`sgi-prod-a1-01`) | Staging (`sgi-staging-a1-01`) | Total | Limite Always Free |
|---|---|---|---|---|
| Compute ARM (`VM.Standard.A1.Flex`) | 2 OCPUs / 12 GB RAM | 2 OCPUs / 12 GB RAM | **4 OCPUs / 24 GB RAM** | 4 OCPUs / 24 GB RAM |
| Boot Volume | 80 GB | 60 GB | **140 GB** | 200 GB (60 GB livres) |
| VCN / NSG | `sgi-vcn-public` / `SGI-NSG` | Reutilizados | **1 VCN** | 2 VCNs |
| NAT Gateway / LB / Reserved IP | 0 / 0 / 0 | 0 / 0 / 0 | **0** | 0 pagos |
| Cloudflare Tunnel + Universal SSL | `sgi` (`sgi.lfconsultoria.dpdns.org`) | `sgi-staging` (`sgi-staging.lfconsultoria.dpdns.org`) | **2 túneis** | Gratuito (`*.lfconsultoria.dpdns.org`) |

---

## 2. Isolamento de Segurança em Staging

- **URL pública:** `https://sgi-staging.lfconsultoria.dpdns.org` (protegida pelas mesmas regras WAF gratuitas da Cloudflare: métodos HTTP, auth malformada, threat score e geo-challenge fora do Brasil exceto `GET /api/health`).
- **E-mail desativado:** `SMTP_USER` e `SMTP_PASSWORD` permanecem vazios no `/opt/sig-v2/.env` de Staging para garantir que nenhum e-mail transacional ou alerta de proventos seja enviado aos usuários a partir de Staging.
- **Consultas automáticas a conectores desativadas:** `docker-compose.staging.yml` força `ENABLE_SCHEDULER=false`, `ENABLE_BOOT_MARKET_SYNC=false`, `ENABLE_DAILY_BENCHMARK_SYNC=false` e `ENABLE_B3_MARKET_CALENDAR_MONTHLY_AUDIT=false` (sobrescrevendo o `.env`), impedindo que Staging consuma cotas/rate-limits de provedores externos (BRAPI, B3, Yahoo, BCB, Tesouro, CoinGecko).
- **Banco isolado:** volume PostgreSQL próprio na VM `sgi-staging-a1-01`, sem qualquer conexão de escrita com a produção, atualizado diariamente ao fim do dia a partir de um dump somente leitura da produção.

---

## 3. Deploy Automático (`stable-15jun`)

- Workflow: `.github/workflows/deploy-oci-staging.yml` (`Deploy to OCI Staging`), usando `docker-compose.staging.yml` para declarar `ENVIRONMENT=staging` e `APP_BRANCH=stable-15jun` sem enfraquecer a validação fail-closed de produção.
- Disparo automático após `SIG v2 CI/CD` aprovado em push na branch `stable-15jun`, ou manual via `workflow_dispatch` (sempre resolvendo a partir de `origin/stable-15jun`).
- Secret adicional usado: `OCI_STAGING_HOST` (reutiliza `OCI_USER`, `OCI_SSH_KEY` e `OCI_SSH_PORT`).
- Valida o deploy executando `scripts/oci_smoke_test.sh`.

---

## 4. Sincronização Diária do Banco de Produção para Staging

- **Automação diária (fim do dia):** Workflow `.github/workflows/sync-prod-db-to-staging.yml` (`Sync Production DB to Staging`), agendado para **02:30 UTC (23:30 BRT)** — logo após os fechamentos diários e a reconciliação TWR das 23:05 em produção — e também acionável manualmente via `workflow_dispatch`.
- **Fluxo seguro:** gera `pg_dump -Fc` somente leitura em `sgi-prod-a1-01` via stream SSH (zero escrita na VM de produção), valida cabeçalho `PGDMP` e SHA-256, transfere para Staging, para o container `backend`, executa `pg_restore --clean --if-exists --no-owner --no-privileges --single-transaction --exit-on-error`, limpa o Redis (`FLUSHDB`), rotaciona `SECRET_KEY` no `.env` de Staging (invalidando todos os access/refresh JWTs emitidos antes do restore), recria o `backend` (aplicando migrations `runtime-safe` de `stable-15jun` quando houver), confirma `ENABLE_SCHEDULER=false` e valida `scripts/oci_smoke_test.sh`. Ambos os workflows de Staging compartilham o mesmo `concurrency.group` (`oci-staging-mutation`).
- **Nota sobre cron no GitHub Actions:** agendamentos `schedule` rodam automaticamente a partir da branch padrão (`main`); enquanto estiver apenas em `stable-15jun`, o workflow pode ser executado sob demanda via `workflow_dispatch`.

### Re-clonar manualmente sob demanda

A operação realiza apenas leitura (`pg_dump -Fc`) na produção e restaura no PostgreSQL isolado de Staging:

```bash
# 1. Na VM de produção (somente leitura):
docker exec sig-v2-db-1 sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > /tmp/sgi_prod_for_staging.dump

# 2. Transferir o dump para a VM de Staging e remover o arquivo temporário da produção.

# 3. Na VM de Staging (restauração transacional atômica; só remove o dump se tiver sucesso):
docker cp /tmp/sgi_prod_for_staging.dump sig-v2-db-1:/tmp/staging_seed.dump
docker exec sig-v2-db-1 sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists --no-owner --no-privileges --single-transaction --exit-on-error /tmp/staging_seed.dump'
docker exec sig-v2-db-1 rm -f /tmp/staging_seed.dump
rm -f /tmp/sgi_prod_for_staging.dump
```
