#!/usr/bin/env bash
set -euo pipefail
umask 077

# SGI v2 — OCI Production Host Security Audit (Read-Only, 100% Free)
# Executa auditoria contínua de segurança do host OCI (portas, UFW, patches,
# permissões de arquivos sensíveis, Docker daemon, disco e Lynis).
# Não imprime segredos, tokens ou conteúdo do .env.

REPORT_DIR=""
SKIP_LYNIS="false"
APP_DIR_OVERRIDE="${SGI_APP_DIR:-}"
ENV_ALERT_FILE="/etc/sgi-security-audit.env"

usage() {
  cat <<'EOF'
Uso: bash scripts/oci_host_security_audit.sh [--report-dir DIR] [--app-dir DIR] [--skip-lynis]

Opções:
  --report-dir DIR  Diretório para gravar o relatório (padrão: /var/log/sgi-security-audit se root, senão /tmp/sgi-security-audit).
  --app-dir DIR     Diretório da aplicação (padrão: SGI_APP_DIR, /opt/sig-v2 ou /opt/sgi-v2).
  --skip-lynis      Pula a etapa do Lynis (útil para checagem rápida).
EOF
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --report-dir)
      shift
      [ "$#" -gt 0 ] || { echo "[oci-host-audit] ERRO: --report-dir requer um caminho." >&2; exit 2; }
      REPORT_DIR="$1"
      ;;
    --app-dir)
      shift
      [ "$#" -gt 0 ] || { echo "[oci-host-audit] ERRO: --app-dir requer um caminho." >&2; exit 2; }
      APP_DIR_OVERRIDE="$1"
      ;;
    --skip-lynis) SKIP_LYNIS="true" ;;
    -h|--help) usage; exit 0 ;;
    *) echo "[oci-host-audit] ERRO: argumento desconhecido: $1" >&2; usage >&2; exit 2 ;;
  esac
  shift
done

if [ -z "${REPORT_DIR}" ]; then
  if [ "$(id -u)" -eq 0 ]; then
    REPORT_DIR="/var/log/sgi-security-audit"
  else
    REPORT_DIR="/tmp/sgi-security-audit"
  fi
fi

if [ -n "${APP_DIR_OVERRIDE}" ] && [ -d "${APP_DIR_OVERRIDE}" ]; then
  APP_DIR="$(realpath -e -- "${APP_DIR_OVERRIDE}")"
elif [ -d "/opt/sig-v2" ]; then
  APP_DIR="$(realpath -e -- "/opt/sig-v2")"
elif [ -d "/opt/sgi-v2" ]; then
  APP_DIR="$(realpath -e -- "/opt/sgi-v2")"
else
  APP_DIR=""
fi

mkdir -p "${REPORT_DIR}"
TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
REPORT_FILE="${REPORT_DIR}/audit-${TIMESTAMP}.log"

FAIL_COUNT=0
WARN_COUNT=0
FAILED_CHECKS=()
WARN_CHECKS=()

record() {
  printf '%s\n' "$1" | tee -a "${REPORT_FILE}"
}

ok() {
  record "[OK] $1"
}

warn() {
  WARN_COUNT=$((WARN_COUNT + 1))
  WARN_CHECKS+=("$1")
  record "[WARN] $1"
}

fail_check() {
  FAIL_COUNT=$((FAIL_COUNT + 1))
  FAILED_CHECKS+=("$1")
  record "[FAIL] $1"
}

record "=========================================================="
record "SGI v2 OCI Host Security Audit — ${TIMESTAMP}"
record "Host: $(hostname) | Kernel: $(uname -r) | Arch: $(uname -m)"
record "=========================================================="

# 1. Portas TCP públicas proibidas no host (80, 443, 8000, 5432, 6379)
if command -v ss >/dev/null 2>&1; then
  EXPOSED="$(ss -ltnH | awk '{print $4}' | grep -E ':(80|443|8000|5432|6379)$' || true)"
  if [ -n "${EXPOSED}" ]; then
    fail_check "Portas de aplicação/dados expostas no host: $(printf '%s' "${EXPOSED}" | tr '\n' ' ')"
  else
    ok "Nenhuma porta pública 80/443/8000/5432/6379 escutando no host"
  fi
else
  warn "Comando 'ss' indisponível para inspecionar sockets TCP"
fi

# 2. Firewall UFW
if command -v ufw >/dev/null 2>&1; then
  UFW_OUT="$(ufw status verbose 2>/dev/null || true)"
  if printf '%s' "${UFW_OUT}" | grep -q "Status: active" && printf '%s' "${UFW_OUT}" | grep -q "Default: deny (incoming)"; then
    ok "UFW ativo com política default deny (incoming)"
  else
    fail_check "UFW inativo ou sem default deny (incoming)"
  fi
else
  warn "UFW não encontrado"
fi

# 3. Atualizações de segurança pendentes e unattended-upgrades
if [ -f /etc/apt/apt.conf.d/20auto-upgrades ] && grep -q 'Unattended-Upgrade "1"' /etc/apt/apt.conf.d/20auto-upgrades; then
  ok "unattended-upgrades configurado"
else
  warn "unattended-upgrades não configurado em /etc/apt/apt.conf.d/20auto-upgrades"
fi

if command -v apt-get >/dev/null 2>&1; then
  SEC_PENDING="$(apt-get -s upgrade 2>/dev/null | grep -i '^Inst ' | grep -ci 'security' || true)"
  if [ "${SEC_PENDING}" -gt 0 ]; then
    warn "Pacotes de segurança pendentes no APT: ${SEC_PENDING}"
  else
    ok "Nenhum pacote de segurança pendente no APT"
  fi
fi

# 4. Docker daemon hardening (/etc/docker/daemon.json)
if [ -f /etc/docker/daemon.json ]; then
  DOCKER_CHECK="$(python3 - <<'PY'
import json
from pathlib import Path
try:
    d = json.loads(Path("/etc/docker/daemon.json").read_text(encoding="utf-8"))
except Exception:
    print("INVALID_JSON")
    raise SystemExit(0)
missing = []
if d.get("live-restore") is not True:
    missing.append("live-restore")
if d.get("no-new-privileges") is not True:
    missing.append("no-new-privileges")
log_opts = d.get("log-opts") or {}
if not log_opts.get("max-size") or not log_opts.get("max-file"):
    missing.append("log-rotation")
print("OK" if not missing else "MISSING:" + ",".join(missing))
PY
)"
  if [ "${DOCKER_CHECK}" = "OK" ]; then
    ok "/etc/docker/daemon.json endurecido (live-restore, no-new-privileges, log-rotation)"
  else
    warn "/etc/docker/daemon.json incompleto (${DOCKER_CHECK})"
  fi
else
  warn "/etc/docker/daemon.json ausente"
fi

# 5. Permissões dos arquivos sensíveis da aplicação
check_perm() {
  local target="$1"
  local expected="$2"
  if [ -e "${target}" ]; then
    if [ -L "${target}" ]; then
      fail_check "Symlink inesperado em caminho sensível: ${target}"
      return
    fi
    local actual
    actual="$(stat -c '%a' "${target}")"
    if [ "${actual}" = "${expected}" ]; then
      ok "Permissão ${actual} verificada em ${target}"
    else
      fail_check "Permissão insegura em ${target}: atual=${actual}, esperado=${expected}"
    fi
  fi
}

if [ -n "${APP_DIR}" ]; then
  check_perm "${APP_DIR}/.env" "600"
  check_perm "${APP_DIR}/.cloudflared" "700"
  check_perm "${APP_DIR}/.cloudflared/tunnel-token" "400"
  check_perm "${APP_DIR}/artifacts/oci-predeploy-backups" "700"
  check_perm "${APP_DIR}/artifacts/real-data-certification" "700"
else
  warn "Diretório da aplicação (/opt/sig-v2 ou /opt/sgi-v2) não encontrado"
fi

# 6. Hardening de SSH e proteção brute-force (Fase 2B)
if [ -f /etc/ssh/sshd_config.d/00-sgi-hardening.conf ]; then
  if command -v sshd >/dev/null 2>&1; then
    SSHD_DUMP="$(sshd -T 2>/dev/null || true)"
    if printf '%s\n' "${SSHD_DUMP}" | grep -Fxq 'permitrootlogin no' && printf '%s\n' "${SSHD_DUMP}" | grep -Fxq 'passwordauthentication no' && printf '%s\n' "${SSHD_DUMP}" | grep -Fxq 'allowtcpforwarding no'; then
      ok "OpenSSH endurecido (00-sgi-hardening.conf efetivo: PermitRootLogin=no, PasswordAuthentication=no, AllowTcpForwarding=no)"
    else
      warn "Drop-in SSH presente, mas sshd -T não confirmou todas as diretivas de hardening efetivas"
    fi
  else
    ok "Drop-in /etc/ssh/sshd_config.d/00-sgi-hardening.conf presente"
  fi
else
  warn "Hardening SSH (Fase 2B) ainda não aplicado (/etc/ssh/sshd_config.d/00-sgi-hardening.conf ausente)"
fi

if command -v systemctl >/dev/null 2>&1 && systemctl is-active --quiet sshguard 2>/dev/null; then
  ok "sshguard ativo (proteção contra força bruta SSH)"
else
  warn "sshguard não está ativo (Fase 2B: oci_ssh_hardening.sh --apply)"
fi

if [ -f /etc/sysctl.d/99-sgi-hardening.conf ]; then
  ok "Hardening sysctl (/etc/sysctl.d/99-sgi-hardening.conf) presente"
else
  warn "Hardening sysctl (/etc/sysctl.d/99-sgi-hardening.conf) ausente"
fi

if command -v systemctl >/dev/null 2>&1 && systemctl is-active --quiet auditd 2>/dev/null; then
  ok "auditd ativo"
else
  warn "auditd inativo ou não instalado"
fi

if command -v systemctl >/dev/null 2>&1 && systemctl is-enabled --quiet sgi-host-maintenance.timer 2>/dev/null; then
  ok "Timer quinzenal de manutenção (sgi-host-maintenance.timer) habilitado"
else
  warn "Timer quinzenal de manutenção (sgi-host-maintenance.timer) não habilitado"
fi

# 7. Uso de disco raiz
ROOT_PCT="$(df -P / | awk 'NR == 2 { gsub("%", "", $5); print $5 }')"
if [ "${ROOT_PCT}" -ge 85 ]; then
  fail_check "Disco raiz em ${ROOT_PCT}% (>= 85%)"
elif [ "${ROOT_PCT}" -ge 75 ]; then
  warn "Disco raiz em ${ROOT_PCT}% (>= 75%)"
else
  ok "Disco raiz com folga (${ROOT_PCT}% utilizado)"
fi

# 7. Lynis (auditoria gratuita de hardening Linux)
LYNIS_INDEX="N/A"
if [ "${SKIP_LYNIS}" = "false" ]; then
  if command -v lynis >/dev/null 2>&1; then
    LYNIS_TMP="$(mktemp)"
    trap 'rm -f -- "${LYNIS_TMP}"' EXIT
    LYNIS_RC=0
    lynis audit system --quick --no-colors > "${LYNIS_TMP}" 2>&1 || LYNIS_RC=$?
    LYNIS_INDEX="$(grep -E 'Hardening index' "${LYNIS_TMP}" | head -n 1 | sed -E 's/.*Hardening index[[:space:]]*:[[:space:]]*([0-9]+).*/\1/' || true)"
    LYNIS_WARNS="$(grep -cE '^\s*!' "${LYNIS_TMP}" || true)"
    if [ "${LYNIS_RC}" -ne 0 ] || [ -z "${LYNIS_INDEX}" ] || ! [[ "${LYNIS_INDEX}" =~ ^[0-9]+$ ]]; then
      LYNIS_INDEX="${LYNIS_INDEX:-N/A}"
      fail_check "Lynis falhou ou não gerou Hardening Index válido (exit=${LYNIS_RC}, index=${LYNIS_INDEX})"
    elif [ "${LYNIS_WARNS}" -gt 0 ]; then
      warn "Lynis concluído com alertas — Hardening Index: ${LYNIS_INDEX} | Warnings detectados: ${LYNIS_WARNS}"
    else
      ok "Lynis concluído — Hardening Index: ${LYNIS_INDEX} | Warnings detectados: ${LYNIS_WARNS}"
    fi
    {
      echo "--- Resumo Lynis (Warnings / Suggestions) ---"
      grep -E 'Hardening index|Warnings|Suggestions|^\s*!' "${LYNIS_TMP}" | head -n 40 || true
    } >> "${REPORT_FILE}"
  else
    warn "Lynis não instalado (execute oci_host_hardening.sh --apply)"
  fi
fi

# 8. Rotação de relatórios (mantém últimos 8)
ls -1t "${REPORT_DIR}"/audit-*.log 2>/dev/null | tail -n +9 | xargs -r rm -f --

STATUS="OK"
if [ "${FAIL_COUNT}" -gt 0 ]; then
  STATUS="FAIL"
elif [ "${WARN_COUNT}" -gt 0 ]; then
  STATUS="WARN"
fi

record "=========================================================="
record "Resultado: ${STATUS} | Fails: ${FAIL_COUNT} | Warns: ${WARN_COUNT} | Lynis: ${LYNIS_INDEX}"
record "Relatório salvo em: ${REPORT_FILE}"
record "=========================================================="

# 9. Notificação opcional por webhook e/ou e-mail SMTP (sem segredos)
if [ -f "${ENV_ALERT_FILE}" ] && [ ! -L "${ENV_ALERT_FILE}" ]; then
  ENV_PERM="$(stat -c '%a' "${ENV_ALERT_FILE}")"
  ENV_OWNER="$(stat -c '%u' "${ENV_ALERT_FILE}")"
  if [ "${ENV_PERM}" = "600" ] && [ "${ENV_OWNER}" = "0" ]; then
    # shellcheck disable=SC1090
    . "${ENV_ALERT_FILE}"
    SHOULD_NOTIFY="false"
    if [ "${STATUS}" != "OK" ] || [ "${SGI_AUDIT_NOTIFY_ON_OK:-false}" = "true" ]; then
      SHOULD_NOTIFY="true"
    fi

    if [ "${SHOULD_NOTIFY}" = "true" ]; then
      if [ -n "${SGI_AUDIT_WEBHOOK_URL:-}" ] && command -v curl >/dev/null 2>&1; then
        PAYLOAD="$(python3 - "${STATUS}" "${FAIL_COUNT}" "${WARN_COUNT}" "${LYNIS_INDEX}" "$(hostname)" "${FAILED_CHECKS[*]:-none}" <<'PY'
import json
import sys
status, fails, warns, lynis_idx, host, failed_list = sys.argv[1:7]
msg = (
    f"[SGI OCI Security Audit] status={status} host={host} "
    f"fails={fails} warns={warns} lynis={lynis_idx} failed={failed_list}"
)
print(json.dumps({"content": msg, "text": msg}))
PY
)"
        curl -fsS -m 10 -H "Content-Type: application/json" -d "${PAYLOAD}" "${SGI_AUDIT_WEBHOOK_URL}" >/dev/null || true
      fi

      if [ -n "${SGI_AUDIT_EMAIL_TO:-}" ] && command -v python3 >/dev/null 2>&1; then
        EMAIL_ERR=""
        if EMAIL_ERR="$(python3 - "${APP_DIR}" "${REPORT_FILE}" "${STATUS}" "${FAIL_COUNT}" "${WARN_COUNT}" "${LYNIS_INDEX}" "$(hostname)" "${SGI_AUDIT_EMAIL_TO}" "${SGI_AUDIT_EMAIL_FROM:-}" 2>&1 <<'PY'
from email.message import EmailMessage
from pathlib import Path
import smtplib
import ssl
import sys


def load_dotenv_map(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file() or path.is_symlink():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        key, val = line.split("=", 1)
        val = val.strip()
        if val and val[0] in ("'", '"'):
            quote = val[0]
            buf: list[str] = []
            escaped = False
            closed = False
            for ch in val[1:]:
                if quote == '"' and not escaped and ch == "\\":
                    escaped = True
                    continue
                if not escaped and ch == quote:
                    closed = True
                    break
                buf.append(ch)
                escaped = False
            if closed:
                val = "".join(buf)
        else:
            for idx, ch in enumerate(val):
                if ch == "#" and (idx == 0 or val[idx - 1].isspace()):
                    val = val[:idx].rstrip()
                    break
        values[key.strip()] = val
    return values


app_dir, report_file, status, fails, warns, lynis_idx, host, email_to, email_from_override = sys.argv[1:10]
env_map = load_dotenv_map(Path(app_dir) / ".env") if app_dir else {}
smtp_host = env_map.get("SMTP_HOST", "").strip() or "smtp-relay.brevo.com"
smtp_port = int(env_map.get("SMTP_PORT", "").strip() or "587")
smtp_user = env_map.get("SMTP_USER", "").strip()
smtp_password = env_map.get("SMTP_PASSWORD", "")
smtp_use_tls = (env_map.get("SMTP_USE_TLS", "").strip() or "true").lower() not in ("0", "false", "no")
from_addr = (
    email_from_override.strip()
    or env_map.get("EMAILS_FROM_EMAIL", "").strip()
    or "noreply@sgi.lfconsultoria.dpdns.org"
)
recipients = [addr.strip() for addr in email_to.split(",") if addr.strip()]

if not smtp_host or not recipients:
    raise RuntimeError("SMTP_HOST ou destinatário ausente")

report_body = Path(report_file).read_text(encoding="utf-8") if Path(report_file).is_file() else ""
msg = EmailMessage()
msg["Subject"] = f"[SGI OCI Audit] {status} — {host} (Lynis {lynis_idx} | Fails: {fails} | Warns: {warns})"
msg["From"] = from_addr
msg["To"] = ", ".join(recipients)
msg.set_content(
    f"Resumo da Auditoria de Segurança do Host OCI ({host})\n"
    f"Status: {status} | Fails: {fails} | Warns: {warns} | Lynis Hardening Index: {lynis_idx}\n\n"
    f"{report_body}\n"
)

ctx = ssl.create_default_context()
try:
    if smtp_port == 465:
        with smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=15, context=ctx) as server:
            if smtp_user and smtp_password:
                server.login(smtp_user, smtp_password)
            server.send_message(msg)
    else:
        with smtplib.SMTP(smtp_host, smtp_port, timeout=15) as server:
            server.ehlo()
            if smtp_use_tls:
                server.starttls(context=ctx)
                server.ehlo()
            if smtp_user and smtp_password:
                server.login(smtp_user, smtp_password)
            server.send_message(msg)
except Exception as exc:
    print(type(exc).__name__, file=sys.stderr)
    sys.exit(1)
PY
)"; then
          record "[INFO] Resumo da auditoria enviado por e-mail para ${SGI_AUDIT_EMAIL_TO}"
        else
          record "[WARN] Falha ao enviar resumo por e-mail (${EMAIL_ERR:-erro_desconhecido})"
        fi
      fi
    fi
  fi
fi

if [ "${FAIL_COUNT}" -gt 0 ]; then
  exit 1
fi
