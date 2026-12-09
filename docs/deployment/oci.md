# Producao OCI do SGI v2

Estado vigente em 08/12/2026. O SGI v2 opera exclusivamente em duas maquinas isoladas na OCI (100% Always Free): **Staging / Desenvolvimento** (`sgi-staging-a1-01`, branch `stable-15jun`, `https://sgi-staging.lfconsultoria.dpdns.org`) e **Producao** (`sgi-prod-a1-01`, branch `main`, `https://sgi.lfconsultoria.dpdns.org`). O ambiente local Windows/Docker foi descontinuado.

## Release

Todo desenvolvimento e validacao sao feitos na maquina de **Staging OCI** (`sgi-staging-a1-01`, branch `stable-15jun`, com deploy automatico em `.github/workflows/deploy-oci-staging.yml` apos CI aprovado). Somente apos validacao em Staging, as alteracoes seguem para producao via Pull Request para `main`, CI aprovado e deploy automatico pelo workflow `.github/workflows/deploy-oci.yml` apos o push. O workflow produtivo fixa o SHA aprovado, salva backup pre-deploy, sincroniza `APP_COMMIT_SHA`, reconstrui a aplicacao, valida saude/servicos/smoke e executa a certificacao automatica do release. A execucao so termina com sucesso quando `/ready` confirma a identidade persistida para ambiente, branch, SHA, dataset e revision Alembic.

Nao usar deploy manual por SSH, `git pull`, edicao manual do `.env` ou `docker compose up` para releases normais. Falhas de codigo devem voltar ao ambiente local e seguir por PR. A restauracao de banco e independente de rollback de codigo e deve seguir seu procedimento controlado.

`/health=200` indica saude basica, nao certificacao. `/ready` deve permanecer fail-closed diante de divergencia. Se a automacao nao puder ancorar o dataset anterior valido ou se o dataset mudar, interrompe sem certificar; siga o ciclo completo em `../REAL_DATA_CERTIFICATION_RUNBOOK.md`.

## Seguranca operacional

Mantenha os servicos de dados sem exposicao publica; nao abra portas de aplicacao como contorno para falha. Nao compartilhe secrets, tokens, dados pessoais ou logs brutos. Backups e volumes existentes devem ser preservados durante deploy e recuperacao. O override `docker-compose.oci.yml` aplica hardening de runtime (`no-new-privileges:true`, `cap_drop: [ALL]` com minimo estrito para `backend`, `user: redis` com cache efemero `--save ""` e `/data` em `tmpfs` no Redis, `read_only: true` + `tmpfs`, `pids_limit`, `mem_limit`/`cpus` explícitos por serviço, `healthcheck` no `frontend` com `condition: service_healthy` no `cloudflared`, `net.ipv4.ip_unprivileged_port_start=80` no Nginx e pin `cloudflare/cloudflared:2026.12.0`). Varreduras semanais gratuitas (CodeQL, Trivy, `pip-audit`, `audit-ci`, Ruff Security, Semgrep CE e Architecture Doctor) rodam em `.github/workflows/security-deep-scan.yml` com abertura automatica de Issue `security` em falhas agendadas.

## Documentos

- `oci-execution-index.md`: fluxo e fontes operacionais vigentes.
- `oci-self-hosted-runner-runbook.md`: gatilhos e gates de CI/CD.
- `oci-operations-runbook.md`: observacao e resposta a falhas.
- `oci-backup-restore-runbook.md`: backup automatico e restauracao controlada.
- `oci-host-hardening-runbook.md`: hardening do host OCI (Fase 2 + Fase 2B: `unattended-upgrades`, `daemon.json`, auditoria semanal Lynis, backup off-site criptografado diário e hardening SSH anti-lockout com `sshguard`).
- `oci-cloudflare-tunnel-runbook.md`: tunnel Cloudflare e baseline gratuito de borda (WAF, Rate Limit, TLS 1.2+, Cache Bypass e alertas).
- `oci-staging-runbook.md`: ambiente de Staging na OCI (`sgi-staging-a1-01`, branch `stable-15jun`, `sgi-staging.lfconsultoria.dpdns.org`, réplica isolada do banco de produção e deploy automático 100% Always Free).
- `oci-first-deploy-runbook.md` e `oci-smoke-test-runbook.md`: registros de provisionamento/laboratorio; nao usar para deploy atual de producao.
