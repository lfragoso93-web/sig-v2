# SGI v2 — Hardening do Host OCI e Auditoria Semanal (Fase 2)

> Escopo: endurecimento do sistema operacional Ubuntu, daemon Docker, auditoria semanal gratuita (Lynis + baseline contínuo) e cópia off-site criptografada de backups pré-deploy na VM produtiva OCI.
>
> **Fora de escopo desta etapa (reservado para Fase 2B):** alterações de acesso SSH (`sshd_config`, portas SSH, chaves, `sshguard`/`fail2ban` ou OCI Bastion) e segregação de rede/senha do Redis.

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
- Instala **`lynis`** e habilita o timer semanal **`sgi-host-security-audit.timer`** (segundas-feiras às 07:00 UTC / 04:00 BRT, com `Nice=15` e `MemoryMax=256M`).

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

### Alerta opcional por Webhook (Discord / Slack / Telegram)
Crie `/etc/sgi-security-audit.env` fora do Git com permissão `600`:

```bash
sudo install -m 600 /dev/null /etc/sgi-security-audit.env
# Adicione: SGI_AUDIT_WEBHOOK_URL="https://..."
```

O alerta envia apenas metadados (`status`, `host`, `fails`, `warns`, `lynis`, nomes dos checks falhos) — nunca valores de `.env` ou segredos.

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

## 4. NO-GO

- Não editar `sshd_config`, portas SSH ou regras SSH do UFW por este script.
- Não armazenar chave privada de descriptografia (`age` ou `gpg`) dentro da VM OCI.
- Não executar `docker compose down -v` nem apagar `postgres_data`.
- Não commitar `.env`, webhooks ou chaves de backup no repositório Git.
