# SGI v2 — Hardening do Host OCI e Auditoria Semanal (Fase 2)

> Escopo: endurecimento do sistema operacional Ubuntu, daemon Docker, auditoria semanal gratuita (Lynis + baseline contínuo), cópia off-site criptografada de backups pré-deploy (Fase 2) e hardening de acesso SSH anti-lockout + timer diário de backup off-site (Fase 2B) na VM produtiva OCI.

## 1. Aplicar o Hardening na VM OCI (sem downtime de SSH ou banco)

Após o merge desta revisão em `main` e o deploy automático atualizar `/opt/sig-v2` (ou `/opt/sgi-v2`), execute primeiro em modo simulação (`--dry-run`) e depois `--apply`:

```bash
cd /opt/sig-v2  # ou /opt/sgi-v2

# 1) Simulação segura (read-only)
sudo bash scripts/oci_host_hardening.sh --dry-run

# 2) Aplicação efetiva (instala unattended-upgrades + lynis, endurece daemon.json,
#    reforça permissões de .env/.cloudflared/artifacts e ativa timer semanal)
sudo bash scripts/oci_host_hardening.sh --apply
```

O que o script faz (idempotente):
- Ativa **`unattended-upgrades`** restrito a pacotes de segurança, com `Automatic-Reboot "false"` (nunca reinicia o PostgreSQL automaticamente).
- Atualiza `/etc/docker/daemon.json` (preservando chaves existentes e criando backup datado) com:
  - `"live-restore": true`
  - `"no-new-privileges": true`
  - `"log-driver": "json-file"` com `"max-size": "10m"` e `"max-file": "3"` (previne disco cheio por logs).
- Garante permissões restritivas: `.env` (`600`), `.cloudflared` (`700`), `.cloudflared/tunnel-token` (`400`) e pastas de backup/certificação (`700`).
- Instala **`lynis`**, **`libpam-tmpdir`**, **`libpam-pwquality`**, **`debsums`**, **`apt-show-versions`**, **`auditd`** e **`acct`**, purga pacotes residuais (`rc`) e habilita os timers **`sgi-host-security-audit.timer`** (semanal, segundas-feiras às 07:00 UTC / 04:00 BRT, com `Nice=15` e `MemoryMax=1G`) e **`sgi-host-maintenance.timer`** (quinzenal, dias 1 e 15 às 06:00 UTC / 03:00 BRT, `Persistent=false`, executando `scripts/oci_host_maintenance.sh --apply` com updates de segurança, limpeza de kernels obsoletos, `CHECKPOINT` no PostgreSQL e reboot condicional somente quando `/var/run/reboot-required` existir).
- Aplica hardening adicional do Lynis compatível com Docker: `/etc/sysctl.d/99-sgi-hardening.conf` (rede/kernel sem alterar `ip_forward`), bloqueio de core dumps (`/etc/security/limits.d/99-sgi-coredump.conf`), blacklist de protocolos legados/USB (`/etc/modprobe.d/99-sgi-blacklist.conf`), regras baseline do `auditd` (`/etc/audit/rules.d/99-sgi-baseline.rules` monitorando identidade, `sudoers`, `daemon.json` e `sysctl.d`), permissões restritivas em `/etc/crontab` e `/etc/cron.*`, banners legais (`/etc/issue` e `/etc/issue.net`) e padrões restritos em `/etc/login.defs` (`UMASK 027`, `PASS_MIN_DAYS 1`, `PASS_MAX_DAYS 365`, `SHA_CRYPT_*_ROUNDS`).

Para ativar imediatamente as novas opções do Docker daemon sem parar containers (graças ao `live-restore: true`), execute em janela controlada:

```bash
sudo systemctl reload docker
```

## 2. Executar e Inspecionar a Auditoria Semanal Gratuita do Host

```bash
# Execução manual sob demanda (100% read-only)
sudo bash scripts/oci_host_security_audit.sh

# Verificar próximo agendamento e logs do systemd timer
systemctl list-timers sgi-host-security-audit.timer
journalctl -u sgi-host-security-audit.service -n 50 --no-pager
ls -la /var/log/sgi-security-audit/
```

A auditoria verifica:
- Ausência de portas públicas `80/443/8000/5432/6379` no host (`ss -ltnH`);
- `ufw` ativo com `default deny (incoming)`;
- `unattended-upgrades` ativo e contagem de patches de segurança pendentes;
- `/etc/docker/daemon.json` endurecido;
- Permissões exatas de `.env`, `.cloudflared` e diretórios de artefatos;
- Espaço em disco raiz (`< 75%` OK, `>= 75%` WARN, `>= 85%` FAIL);
- **Lynis** (`lynis audit system --quick --no-colors`) com *Hardening Index* e warnings.

### Notificação por E-mail (SMTP) e/ou Webhook (Discord / Slack / Telegram)
Crie `/etc/sgi-security-audit.env` fora do Git com permissão `600` (proprietário `root:root`):

```bash
sudo install -o root -g root -m 600 /dev/null /etc/sgi-security-audit.env
# E-mail direto reaproveitando o SMTP (Brevo) já configurado em /opt/sig-v2/.env:
#   SGI_AUDIT_EMAIL_TO="seu-email@dominio.com"
#   SGI_AUDIT_NOTIFY_ON_OK="true"   # opcional: envia resumo semanal mesmo quando OK
# Webhook opcional:
#   SGI_AUDIT_WEBHOOK_URL="https://..."
```

O alerta envia apenas metadados e o resumo do relatório de auditoria (`status`, `host`, `fails`, `warns`, `lynis`, checks) — nunca valores de `.env`, senhas SMTP ou segredos.

## 3. Backup Off-Site Criptografado (100% Gratuito)

Os backups automáticos pré-deploy ficam em `artifacts/oci-predeploy-backups/run-*` na própria VM. Para manter uma cópia criptografada fora da VM sem custo:
- **OCI Object Storage (Always Free):** 20 GB grátis; ou
- **Cloudflare R2 (Free):** 10 GB grátis.

### Regra de ouro de criptografia assimétrica (`age`)
1. **Na sua máquina local (fora da VM OCI):** gere um par de chaves com `age-keygen -o sgi-backup-private.key` e guarde a chave **privada** em cofre seguro/offline.
2. **Na VM OCI:** copie **apenas a chave pública** (`age1...`) para `/etc/sgi-backup-age.pub` (`chmod 644`). Mesmo se a VM for comprometida, ninguém consegue descriptografar os backups off-site.
3. Teste em modo simulação e depois execute:

```bash
# Exemplo com OCI Object Storage (Always Free 20 GB)
sudo apt-get install -y --no-install-recommends age
export SGI_BACKUP_AGE_RECIPIENT_FILE=/etc/sgi-backup-age.pub
export SGI_OFFSITE_OCI_BUCKET=sgi-prod-backups
export SGI_OFFSITE_OCI_PREFIX=predeploy-backups

bash scripts/oci_offsite_backup_sync.sh --dry-run --target oci
bash scripts/oci_offsite_backup_sync.sh --execute --target oci
```

Para **Cloudflare R2**, use `--target r2` com `SGI_OFFSITE_RCLONE_REMOTE="r2:sgi-prod-backups/predeploy-backups"`.

### Automação diária do backup off-site (systemd timer — Fase 2B)
Após validar o `--dry-run` e criar `/etc/sgi-offsite-backup.env` (`chmod 600`), habilite o envio diário (05:30 UTC / 02:30 BRT):

```bash
sudo bash scripts/oci_offsite_backup_install_timer.sh --dry-run
sudo bash scripts/oci_offsite_backup_install_timer.sh --apply
systemctl list-timers sgi-offsite-backup.timer
```

## 4. Fase 2B — Hardening Seguro de SSH (com trava anti-lockout)

O script `scripts/oci_ssh_hardening.sh` aplica `/etc/ssh/sshd_config.d/00-sgi-hardening.conf` (prefixo `00-` para precedência *first-match* no OpenSSH sobre `50-cloud-init.conf`, definindo `PermitRootLogin no`, `PasswordAuthentication no`, `KbdInteractiveAuthentication no`, `AuthenticationMethods publickey`, `MaxAuthTries 3`, `X11Forwarding no`, `AllowTcpForwarding no`, `AllowAgentForwarding no`, `AllowUsers <usuario>`) e instala o `sshguard` (proteção leve contra força bruta SSH).

Seguranças embutidas contra lockout:
- **Não altera a porta SSH** (mantém compatibilidade total com `OCI_SSH_PORT` do `deploy-oci.yml`).
- Valida o material criptográfico de cada chave em `~/.ssh/authorized_keys` via `ssh-keygen -l -f` antes de qualquer alteração.
- Executa `sshd -t` e confirma a precedência efetiva via `sshd -T` após gravar o arquivo, fazendo **rollback automático** caso falhe ou alguma diretiva seja sobrescrita.
- Usa `systemctl reload ssh` (preserva a sessão SSH atual).

```bash
cd /opt/sig-v2  # ou /opt/sgi-v2

# 1) Simulação segura (valida authorized_keys e exibe drop-in planejado)
sudo bash scripts/oci_ssh_hardening.sh --dry-run --allow-user ubuntu

# 2) Aplicação efetiva (mantenha a sessão atual aberta e teste um novo login em outro terminal!)
sudo bash scripts/oci_ssh_hardening.sh --apply --allow-user ubuntu
```

## 5. NO-GO

- Não encerrar a sessão SSH atual após rodar `oci_ssh_hardening.sh --apply` sem antes confirmar novo login em um segundo terminal.
- Não alterar a porta SSH sem atualizar simultaneamente `OCI_SSH_PORT` nos GitHub Repository Secrets.
- Não armazenar chave privada de descriptografia (`age` ou `gpg`) dentro da VM OCI.
- Não executar `docker compose down -v` nem apagar `postgres_data`.
- Não commitar `.env`, webhooks ou chaves de backup no repositório Git.
