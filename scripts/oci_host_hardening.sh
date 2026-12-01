#!/usr/bin/env bash
set -euo pipefail
umask 022

# SGI v2 — OCI Production Host Hardening (Phase 2)
# Escopo:
#   - Atualizações automáticas de segurança do Ubuntu (unattended-upgrades, sem reboot automático)
#   - Hardening do daemon Docker (/etc/docker/daemon.json: live-restore, no-new-privileges, rotação de logs)
#   - Permissões restritivas em arquivos sensíveis da aplicação (.env, .cloudflared, backups/certificação)
#   - Instalação do Lynis + timer semanal systemd (sgi-host-security-audit.timer)
#
# FORA DE ESCOPO (intencionalmente intocado nesta fase):
#   - Qualquer alteração de SSH (sshd_config, portas SSH, authorized_keys, sshguard/fail2ban, regras SSH no UFW)
#   - Recriação/remoção de containers ou volumes Docker (postgres_data nunca é tocado)

MODE="dry-run"
RELOAD_DOCKER="false"
APP_DIR_OVERRIDE=""

usage() {
  cat <<'EOF'
Uso: sudo bash scripts/oci_host_hardening.sh [--dry-run | --apply] [--reload-docker] [--app-dir /opt/sgi-v2]

Opções:
  --dry-run         Apenas exibe as ações planejadas sem modificar o host (padrão).
  --apply           Aplica o hardening no host OCI (requer root/sudo).
  --reload-docker   Executa `systemctl reload docker` após atualizar /etc/docker/daemon.json (apenas com --apply).
  --app-dir PATH    Sobrescreve o diretório da aplicação (padrão: detecta /opt/sig-v2 ou /opt/sgi-v2).
EOF
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --dry-run) MODE="dry-run" ;;
    --apply) MODE="apply" ;;
    --reload-docker) RELOAD_DOCKER="true" ;;
    --app-dir)
      shift
      [ "$#" -gt 0 ] || { echo "[oci-host-hardening] ERRO: --app-dir requer um caminho." >&2; exit 2; }
      APP_DIR_OVERRIDE="$1"
      ;;
    -h|--help) usage; exit 0 ;;
    *) echo "[oci-host-hardening] ERRO: argumento desconhecido: $1" >&2; usage >&2; exit 2 ;;
  esac
  shift
done

log() {
  printf '[oci-host-hardening] %s\n' "$1"
}

fail() {
  printf '[oci-host-hardening] ERRO: %s\n' "$1" >&2
  exit 1
}

resolve_app_dir() {
  if [ -n "${APP_DIR_OVERRIDE}" ]; then
    [ -d "${APP_DIR_OVERRIDE}" ] || fail "diretório informado não existe: ${APP_DIR_OVERRIDE}"
    realpath -e -- "${APP_DIR_OVERRIDE}"
  elif [ -d "/opt/sig-v2" ]; then
    realpath -e -- "/opt/sig-v2"
  elif [ -d "/opt/sgi-v2" ]; then
    realpath -e -- "/opt/sgi-v2"
  else
    fail "diretório da aplicação não encontrado em /opt/sig-v2 ou /opt/sgi-v2 (use --app-dir)"
  fi
}

APP_DIR="$(resolve_app_dir)"
AUDIT_SCRIPT="${APP_DIR}/scripts/oci_host_security_audit.sh"
MAINT_SCRIPT="${APP_DIR}/scripts/oci_host_maintenance.sh"
[ -f "${AUDIT_SCRIPT}" ] || fail "script de auditoria não encontrado em ${AUDIT_SCRIPT}"
[ -f "${MAINT_SCRIPT}" ] || fail "script de manutenção não encontrado em ${MAINT_SCRIPT}"

log "Modo: ${MODE}"
log "Diretório da aplicação: ${APP_DIR}"
log "Nota: configurações de SSH permanecem intocadas nesta fase."

if [ "${MODE}" = "apply" ] && [ "$(id -u)" -ne 0 ]; then
  fail "--apply requer execução como root (use sudo)"
fi

# 1. Pacotes de segurança e auditoria (unattended-upgrades + lynis + ferramentas leves Lynis)
if [ "${MODE}" = "dry-run" ]; then
  log "[dry-run] Instalaria pacotes: unattended-upgrades apt-listchanges lynis libpam-tmpdir libpam-pwquality debsums apt-show-versions auditd acct"
  log "[dry-run] Escreveria /etc/apt/apt.conf.d/20auto-upgrades e /etc/apt/apt.conf.d/51sgi-unattended-upgrades (Automatic-Reboot=false)"
else
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -qq
  apt-get install -y --no-install-recommends \
    unattended-upgrades \
    apt-listchanges \
    lynis \
    libpam-tmpdir \
    libpam-pwquality \
    debsums \
    apt-show-versions \
    auditd \
    acct

  # Remove configurações residuais de pacotes já desinstalados (Lynis PKGS-7346)
  RESIDUAL_PKGS="$(dpkg --list | awk '/^rc/ {print $2}' || true)"
  if [ -n "${RESIDUAL_PKGS}" ]; then
    # shellcheck disable=SC2086
    dpkg --purge ${RESIDUAL_PKGS} >/dev/null || true
    log "OK: pacotes residuais (estado rc) purgados"
  fi
  systemctl enable --now auditd || true
  systemctl enable --now acct || true

  cat > /etc/apt/apt.conf.d/20auto-upgrades <<'EOF'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Download-Upgradeable-Packages "1";
APT::Periodic::AutocleanInterval "7";
APT::Periodic::Unattended-Upgrade "1";
EOF

  cat > /etc/apt/apt.conf.d/51sgi-unattended-upgrades <<'EOF'
Unattended-Upgrade::Allowed-Origins {
    "${distro_id}:${distro_codename}-security";
    "${distro_id}ESMApps:${distro_codename}-apps-security";
    "${distro_id}ESM:${distro_codename}-infra-security";
};
Unattended-Upgrade::Remove-Unused-Kernel-Packages "true";
Unattended-Upgrade::Remove-Unused-Dependencies "true";
Unattended-Upgrade::Automatic-Reboot "false";
EOF
  chmod 0644 /etc/apt/apt.conf.d/20auto-upgrades /etc/apt/apt.conf.d/51sgi-unattended-upgrades
  systemctl enable --now unattended-upgrades
  log "OK: unattended-upgrades configurado (apenas patches de segurança, sem reboot automático)"
fi

# 2. Hardening do daemon Docker (/etc/docker/daemon.json)
DAEMON_JSON="/etc/docker/daemon.json"
if [ "${MODE}" = "dry-run" ]; then
  log "[dry-run] Mesclaria ${DAEMON_JSON} com: live-restore=true, no-new-privileges=true, log-driver=json-file (max-size=10m, max-file=3)"
else
  mkdir -p /etc/docker
  if [ -f "${DAEMON_JSON}" ]; then
    cp -a "${DAEMON_JSON}" "${DAEMON_JSON}.bak.$(date -u +%Y%m%dT%H%M%SZ)"
  fi
  python3 - "${DAEMON_JSON}" <<'PY'
import json
import sys
from pathlib import Path

path = Path(sys.argv[1])
data = {}
if path.exists():
    raw = path.read_text(encoding="utf-8").strip()
    if raw:
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise SystemExit("daemon.json precisa ser um objeto JSON")

data["live-restore"] = True
data["no-new-privileges"] = True
data["log-driver"] = "json-file"
log_opts = data.get("log-opts")
if not isinstance(log_opts, dict):
    log_opts = {}
log_opts.setdefault("max-size", "10m")
log_opts.setdefault("max-file", "3")
data["log-opts"] = log_opts

tmp = path.with_suffix(".json.tmp")
tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
tmp.chmod(0o644)
tmp.replace(path)
PY
  log "OK: ${DAEMON_JSON} atualizado e validado"
  if [ "${RELOAD_DOCKER}" = "true" ]; then
    systemctl reload docker
    log "OK: systemctl reload docker executado (live-restore preserva containers em execução)"
  else
    log "AVISO: execute 'sudo systemctl reload docker' em janela controlada para ativar as novas opções do daemon."
  fi
fi

# 3. Permissões restritivas nos caminhos sensíveis da aplicação
apply_perm() {
  local target="$1"
  local perm="$2"
  local kind="$3"
  if [ -L "${target}" ]; then
    fail "caminho sensível é symlink inesperado: ${target}"
  fi
  if [ "${kind}" = "file" ] && [ -f "${target}" ]; then
    if [ "${MODE}" = "dry-run" ]; then
      log "[dry-run] chmod ${perm} ${target}"
    else
      chmod "${perm}" "${target}"
      log "OK: chmod ${perm} ${target}"
    fi
  elif [ "${kind}" = "dir" ] && [ -d "${target}" ]; then
    if [ "${MODE}" = "dry-run" ]; then
      log "[dry-run] chmod ${perm} ${target}"
    else
      chmod "${perm}" "${target}"
      log "OK: chmod ${perm} ${target}"
    fi
  fi
}

apply_perm "${APP_DIR}/.env" "600" "file"
apply_perm "${APP_DIR}/.cloudflared" "700" "dir"
apply_perm "${APP_DIR}/.cloudflared/tunnel-token" "400" "file"
apply_perm "${APP_DIR}/artifacts/oci-predeploy-backups" "700" "dir"
apply_perm "${APP_DIR}/artifacts/real-data-certification" "700" "dir"

# 4. Systemd service + timer semanal de auditoria gratuita (Lynis + baseline contínuo)
SERVICE_PATH="/etc/systemd/system/sgi-host-security-audit.service"
TIMER_PATH="/etc/systemd/system/sgi-host-security-audit.timer"
LOG_DIR="/var/log/sgi-security-audit"

if [ "${MODE}" = "dry-run" ]; then
  log "[dry-run] Criaria ${LOG_DIR} (0750), ${SERVICE_PATH} e ${TIMER_PATH} (segunda-feira 07:00 UTC / 04:00 BRT)"
else
  install -d -o root -g adm -m 0750 "${LOG_DIR}"

  cat > "${SERVICE_PATH}" <<EOF
[Unit]
Description=SGI v2 Weekly OCI Host Security Audit (Baseline + Lynis)
After=network-online.target docker.service

[Service]
Type=oneshot
Nice=15
IOSchedulingClass=idle
MemoryMax=1G
Environment=SGI_APP_DIR=${APP_DIR}
ExecStart=/usr/bin/env bash ${AUDIT_SCRIPT} --report-dir ${LOG_DIR}
EOF

  cat > "${TIMER_PATH}" <<'EOF'
[Unit]
Description=Run SGI v2 Weekly OCI Host Security Audit every Monday

[Timer]
OnCalendar=Mon *-*-* 07:00:00 UTC
RandomizedDelaySec=15m
Persistent=true

[Install]
WantedBy=timers.target
EOF

  chmod 0644 "${SERVICE_PATH}" "${TIMER_PATH}"
  systemctl daemon-reload
  systemctl enable --now sgi-host-security-audit.timer
  log "OK: timer semanal sgi-host-security-audit.timer habilitado"
fi

# 4b. Systemd service + timer quinzenal de manutenção (updates de segurança + reboot condicional às 03:00 BRT)
MAINT_SERVICE_PATH="/etc/systemd/system/sgi-host-maintenance.service"
MAINT_TIMER_PATH="/etc/systemd/system/sgi-host-maintenance.timer"

if [ "${MODE}" = "dry-run" ]; then
  log "[dry-run] Criaria ${MAINT_SERVICE_PATH} e ${MAINT_TIMER_PATH} (quinzenal: dias 1 e 15 às 06:00 UTC / 03:00 BRT, Persistent=false)"
else
  cat > "${MAINT_SERVICE_PATH}" <<EOF
[Unit]
Description=SGI v2 Biweekly OCI Host Maintenance (Security Updates + Conditional Reboot)
After=network-online.target docker.service

[Service]
Type=oneshot
Nice=15
IOSchedulingClass=idle
Environment=SGI_APP_DIR=${APP_DIR}
ExecStart=/usr/bin/env bash ${MAINT_SCRIPT} --apply --app-dir ${APP_DIR}
EOF

  cat > "${MAINT_TIMER_PATH}" <<'EOF'
[Unit]
Description=Run SGI v2 Biweekly OCI Host Maintenance on day 1 and 15 (03:00 BRT / 06:00 UTC)

[Timer]
OnCalendar=*-*-01,15 06:00:00 UTC
RandomizedDelaySec=10m
Persistent=false

[Install]
WantedBy=timers.target
EOF

  chmod 0644 "${MAINT_SERVICE_PATH}" "${MAINT_TIMER_PATH}"
  systemctl daemon-reload
  systemctl enable --now sgi-host-maintenance.timer
  log "OK: timer quinzenal sgi-host-maintenance.timer habilitado (dias 1 e 15 às 06:00 UTC / 03:00 BRT)"
fi

# 5. Hardening adicional de kernel, limites, protocolos, banners e login.defs (Lynis)
SYSCTL_FILE="/etc/sysctl.d/99-sgi-hardening.conf"
LIMITS_FILE="/etc/security/limits.d/99-sgi-coredump.conf"
MODPROBE_FILE="/etc/modprobe.d/99-sgi-blacklist.conf"

if [ "${MODE}" = "dry-run" ]; then
  log "[dry-run] Escreveria ${SYSCTL_FILE} (hardening de kernel/rede compatível com Docker, sem alterar ip_forward)"
  log "[dry-run] Escreveria ${LIMITS_FILE} (desabilita core dumps), ${MODPROBE_FILE} (blacklist dccp/sctp/rds/tipc/usb-storage)"
  log "[dry-run] Configuraria banners legais em /etc/issue e /etc/issue.net, regras baseline em /etc/audit/rules.d/99-sgi-baseline.rules, permissões restritivas em /etc/cron* e endureceria /etc/login.defs (UMASK 027, PASS_MIN/MAX_DAYS, SHA_CRYPT rounds)"
else
  cat > "${SYSCTL_FILE}" <<'EOF'
# Managed by SGI v2 scripts/oci_host_hardening.sh (Lynis KRNL-6000)
# Nota: net.ipv4.ip_forward permanece gerenciado pelo Docker (não desabilitar).
fs.suid_dumpable = 0
kernel.dmesg_restrict = 1
kernel.kptr_restrict = 2
kernel.sysrq = 0
kernel.yama.ptrace_scope = 1
net.ipv4.conf.all.accept_redirects = 0
net.ipv4.conf.default.accept_redirects = 0
net.ipv4.conf.all.send_redirects = 0
net.ipv4.conf.default.send_redirects = 0
net.ipv4.conf.all.log_martians = 1
net.ipv4.conf.default.log_martians = 1
net.ipv4.conf.all.rp_filter = 1
net.ipv4.conf.default.rp_filter = 1
net.ipv4.icmp_echo_ignore_broadcasts = 1
net.ipv4.icmp_ignore_bogus_error_responses = 1
net.ipv4.tcp_syncookies = 1
net.ipv6.conf.all.accept_redirects = 0
net.ipv6.conf.default.accept_redirects = 0
EOF
  chmod 0644 "${SYSCTL_FILE}"
  sysctl --system >/dev/null
  log "OK: ${SYSCTL_FILE} aplicado via sysctl --system"

  cat > "${LIMITS_FILE}" <<'EOF'
# Managed by SGI v2 scripts/oci_host_hardening.sh (Lynis KRNL-5820)
* hard core 0
* soft core 0
EOF
  chmod 0644 "${LIMITS_FILE}"

  cat > "${MODPROBE_FILE}" <<'EOF'
# Managed by SGI v2 scripts/oci_host_hardening.sh (Lynis NETW-3200 / USB-1000)
install dccp /bin/true
install sctp /bin/true
install rds /bin/true
install tipc /bin/true
install usb-storage /bin/true
EOF
  chmod 0644 "${MODPROBE_FILE}"

  BANNER_TEXT="WARNING: Authorized access only. Unauthorized access or misuse is strictly prohibited and subject to legal and criminal prosecution. All activity on this SGI production host is monitored and recorded; disconnect immediately if you are not an authorized user."
  printf '%s\n' "${BANNER_TEXT}" > /etc/issue
  printf '%s\n' "${BANNER_TEXT}" > /etc/issue.net
  chmod 0644 /etc/issue /etc/issue.net

  AUDIT_RULES_FILE="/etc/audit/rules.d/99-sgi-baseline.rules"
  if [ -d /etc/audit/rules.d ]; then
    cat > "${AUDIT_RULES_FILE}" <<'EOF'
# Managed by SGI v2 scripts/oci_host_hardening.sh (Lynis ACCT-9630)
-w /etc/passwd -p wa -k identity
-w /etc/group -p wa -k identity
-w /etc/shadow -p wa -k identity
-w /etc/gshadow -p wa -k identity
-w /etc/sudoers -p wa -k privilege
-w /etc/sudoers.d -p wa -k privilege
-w /etc/docker/daemon.json -p wa -k docker-config
-w /etc/sysctl.d -p wa -k kernel-config
EOF
    chmod 0640 "${AUDIT_RULES_FILE}"
    if command -v augenrules >/dev/null 2>&1; then
      augenrules --load >/dev/null 2>&1 || true
    fi
    systemctl restart auditd >/dev/null 2>&1 || systemctl reload auditd >/dev/null 2>&1 || true
  fi

  [ -f /etc/crontab ] && chmod 0600 /etc/crontab || true
  for cron_dir in /etc/cron.hourly /etc/cron.daily /etc/cron.weekly /etc/cron.monthly /etc/cron.d; do
    [ -d "${cron_dir}" ] && chmod 0700 "${cron_dir}" || true
  done

  python3 - <<'PY'
import re
from pathlib import Path

path = Path("/etc/login.defs")
if path.exists():
    desired = {
        "UMASK": "027",
        "PASS_MIN_DAYS": "1",
        "PASS_MAX_DAYS": "365",
        "SHA_CRYPT_MIN_ROUNDS": "5000",
        "SHA_CRYPT_MAX_ROUNDS": "10000",
    }
    seen = set()
    updated_lines = []
    for line in path.read_text(encoding="utf-8").splitlines():
        matched_key = None
        for key in desired:
            if re.match(rf"^\s*{key}\b", line):
                matched_key = key
                break
        if matched_key is not None:
            if matched_key not in seen:
                updated_lines.append(f"{matched_key}\t\t{desired[matched_key]}")
                seen.add(matched_key)
        else:
            updated_lines.append(line)
    for key, value in desired.items():
        if key not in seen:
            updated_lines.append(f"{key}\t\t{value}")
    tmp = path.with_name(path.name + ".sgi.tmp")
    tmp.write_text("\n".join(updated_lines) + "\n", encoding="utf-8")
    tmp.chmod(0o644)
    tmp.replace(path)
PY
  log "OK: limits, modprobe blacklist, banners legais e /etc/login.defs endurecidos"
fi

log "Concluído (${MODE})."
