# Ecossistema SG — Regras de Governança, Workspace e Staging OCI

Este workspace (`e:\Sistema Investimentos\App\SGFP\sig-v2`) é o ponto de entrada único para operar o **Ecossistema SG**:
- **SGI (`SG Investimentos`)** — repositório `lfragoso93-web/sig-v2`
- **SGF (`SG Finanças Pessoais`) + Portal do Ecossistema + Console Admin** — repositório `lfragoso93-web/sgf`
- **Authentik (SSO)** — `/opt/authentik`

## 1. Mapa de Ambientes e Acesso SSH

- **Staging OCI (`sgi-staging-a1-01`):** alias SSH local `sgi-staging` (`ssh -o BatchMode=yes sgi-staging "<comando>"`)
- **Produção OCI (`sgi-prod-a1-01`):** alias SSH local `sgi-oci` (somente leitura/diagnóstico para SGI; deploy do SGF apenas **após** PR aprovado e mergeado em `main`)

| Sistema | Repositório GitHub | Caminho na VM `sgi-staging` | Branch Staging | Containers principais | URL de Staging | URL de Produção |
|---|---|---|---|---|---|---|
| **SGI** (`SG Investimentos`) | `lfragoso93-web/sig-v2` | `/opt/sig-v2` (runtime) · `/home/ubuntu/work/sig-v2` (dev) | `stable-15jun` | `sig-v2-frontend-1`, `sig-v2-backend-1`, `sig-v2-db-1`, `sig-v2-redis-1`, `sig-v2-cloudflared-1` | `https://sgi-staging.lfconsultoria.dpdns.org` | `https://sgi.lfconsultoria.dpdns.org` |
| **SGF** (`SG Finanças Pessoais`) + Portal + Console | `lfragoso93-web/sgf` | `/opt/sgf` (`frontend/`, `backend/`, `portal/`, `console/`) | `staging` | `sgf-frontend`, `sgf-backend`, `ecosystem-portal`, `console-admin` | `https://sgf-staging.lfconsultoria.dpdns.org` | `https://sgf.lfconsultoria.dpdns.org` |
| **Authentik** (SSO) | — | `/opt/authentik` | — | `authentik-server`, `authentik-worker` | `https://auth-staging.lfconsultoria.dpdns.org` | `https://auth.lfconsultoria.dpdns.org` |

## 2. Regras Obrigatórias de Desenvolvimento e Promoção (SGI e SGF)

1. **Desenvolvimento exclusivo em Staging OCI (`sgi-staging`):**
   - Nunca desenvolver diretamente na branch `main` nem na VM de produção (`sgi-oci`).
   - Todo desenvolvimento, build, testes e validação visual/funcional ocorrem primeiro em `sgi-staging`.

2. **Promoção obrigatória via GitHub (PR → CI Verde → Merge em `main`) — NUNCA pular esta etapa:**
   - **SGI (`lfragoso93-web/sig-v2`):**
     1. Seguir `.agents/skills/sgi-development/SKILL.md` na branch `stable-15jun`.
     2. Validar em `https://sgi-staging.lfconsultoria.dpdns.org` e confirmar `SIG v2 CI/CD` + `Deploy to OCI Staging` verdes.
     3. Abrir PR `stable-15jun` → `main`, aguardar CI 100% verde e mergear. O deploy em Produção (`sgi-oci`) ocorre **exclusivamente** via GitHub Actions (`Deploy to OCI Production` + `/ready`). Nunca realizar release normal do SGI manualmente por SSH.
   - **SGF (`lfragoso93-web/sgf`):**
     1. Seguir `/opt/sgf/.agents/skills/sgf-development/SKILL.md` na branch `staging` em `sgi-staging:/opt/sgf`.
     2. Validar backend (`docker exec sgf-backend ruff check --no-cache app tests` e `docker exec sgf-backend pytest -q -o cache_dir=/tmp/.pytest_cache`), build (`frontend`/`portal`/`console`) e funcionamento ao vivo em `https://sgf-staging.lfconsultoria.dpdns.org`.
     3. Commitar na branch `staging`, enviar ao GitHub (`origin/staging` — usando `gh` autenticado no Windows local quando a VM não tiver token GitHub) e abrir **PR `staging` → `main`**.
     4. Aguardar 100% do workflow `SGF CI & Security (PR & Main Only)` (`ci-prod.yml`) ficar verde no PR e **mergear o PR em `main` ANTES** de atualizar e reconstruir os containers correspondentes em `sgi-oci:/opt/sgf`.

3. **Documentação Viva Contínua Obrigatória:**
   - Toda feature, correção de bug, migração ou mudança de governança deve atualizar a documentação afetada no **mesmo bloco de trabalho**:
     - **SGI:** `README.md`, `docs/ROADMAP.md`, `docs/deployment/oci-staging-runbook.md` e skills afetadas.
     - **SGF:** `README.md`, `docs/ARQUITETURA.md`, `docs/ROADMAP.md` e `.agents/skills/sgf-development/SKILL.md`.

4. **Isolamento, Segurança e Hardening:**
   - Bancos estritamente isolados (`sgi_db`, `sgf_db`/`sgf_app`, `authentik_db`/`authentik_app`). Nunca cruzar consultas SQL diretamente entre sistemas.
   - Preservar hardening (`read_only: true`, `cap_drop: [ALL]`, `no-new-privileges:true`, não-root, headers de segurança, zero segredos commitados, Actions fixadas por SHA 40 hex).
   - Nunca deletar volumes de banco (`down -v`) ou executar ações destrutivas em produção.
