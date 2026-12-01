#!/usr/bin/env bash
set -euo pipefail
umask 077

# SGI v2 — Biweekly Host Maintenance Window (Security Updates + Conditional Reboot)
# Executado via systemd timer nos dias 1 e 15 de cada mês às 06:00 UTC (03:00 BRT).
# Escopo:
#   - Aplica patches de segurança via `unattended-upgrade` e remove kernels/pacotes obsoletos
#   - Purga configurações residuais de pacotes removidos (estado `rc`)
#   - Se `/var/run/reboot-required` existir (ou `--force-reboot`), executa CHECKPOINT limpo no PostgreSQL
#     e agenda reinício gracioso (`shutdown -r +1`), permitindo encerramento limpo do Docker/PostgreSQL
#   - Se nenhum reboot for necessário, encerra sem downtime
#   - Nunca remove volumes Docker (`postgres_data`) nem altera SSH ou `.env`

MODE="dry-run"
FORCE_REBOOT="false"
APP_DIR_OVERRIDE="${SGI_APP_DIR:-}"
LOG_DIR="/var/log/sgi-security-audit"

usage() {
  cat <<'EOF'
Uso: sudo bash scripts/oci_host_maintenance.sh [--dry-run | --apply] [--force-reboot] [--app-dir DIR]

Opções:
  --dry-run        Exibe as ações planejadas sem modificar o host nem reiniciar (padrão).
  --apply          Executa updates de segurança e reinicia somente se /var/run/reboot-required existir.
  --force-reboot   Força reinício gracioso mesmo sem /var/run/reboot-required (apenas com --apply).
  --app-dir DIR    Sobrescreve o diretório da aplicação (padrão: SGI_APP_DIR, /opt/sig-v2 ou /opt/sgi-v2).
EOF
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --dry-run) MODE="dry-run" ;;
    --apply) MODE="apply" ;;
    --force-reboot) FORCE_REBOOT="true" ;;
    --app-dir)
      shift
      [ "$#" -gt 0 ] || { echo "[oci-host-maint] ERRO: --app-dir requer um caminho." >&2; exit 2; }
      APP_DIR_OVERRIDE="$1"
      ;;
    -h|--help) usage; exit 0 ;;
    *) echo "[oci-host-maint] ERRO: argumento desconhecido: $1" >&2; usage >&2; exit 2 ;;
  esac
  shift
done

if [ -n "${APP_DIR_OVERRIDE}" ] && [ -d "${APP_DIR_OVERRIDE}" ]; then
  APP_DIR="$(realpath -e -- "${APP_DIR_OVERRIDE}")"
elif [ -d "/opt/sig-v2" ]; then
  APP_DIR="$(realpath -e -- "/opt/sig-v2")"
elif [ -d "/opt/sgi-v2" ]; then
  APP_DIR="$(realpath -e -- "/opt/sgi-v2")"
else
  APP_DIR=""
fi

if [ "$(id -u)" -ne 0 ]; then
  if [ "${MODE}" = "apply" ]; then
    echo "[oci-host-maint] ERRO: --apply requer execução como root (use sudo)." >&2
    exit 1
  fi
  LOG_DIR="/tmp/sgi-security-audit"
fi

mkdir -p "${LOG_DIR}"
TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
LOG_FILE="${LOG_DIR}/maintenance-${TIMESTAMP}.log"

log() {
  printf '[oci-host-maint] %s\n' "$1" | tee -a "${LOG_FILE}"
}

log "Início da janela de manutenção (${MODE}) — ${TIMESTAMP}"
log "Diretório da aplicação: ${APP_DIR:-<não detectado>}"

if [ "${MODE}" = "dry-run" ]; then
  log "[dry-run] Executaria: apt-get update, unattended-upgrade, apt-get autoremove -y --purge e purga de pacotes rc."
  if [ -f /var/run/reboot-required ] || [ "${FORCE_REBOOT}" = "true" ]; then
    log "[dry-run] Reboot necessário detectado: executaria CHECKPOINT no PostgreSQL e agendaria shutdown -r +1."
  else
    log "[dry-run] /var/run/reboot-required ausente: nenhum reboot seria agendado."
  fi
  exit 0
fi

export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
if command -v unattended-upgrade >/dev/null 2>&1; then
  UPGRADE_RC=0
  unattended-upgrade >> "${LOG_FILE}" 2>&1 || UPGRADE_RC=$?
  if [ "${UPGRADE_RC}" -ne 0 ]; then
    log "ERRO: unattended-upgrade falhou (exit=${UPGRADE_RC}); abortando manutenção sem reboot."
    exit "${UPGRADE_RC}"
  fi
  log "OK: unattended-upgrade executado"
else
  log "ERRO: binário 'unattended-upgrade' não encontrado; abortando manutenção."
  exit 1
fi

apt-get autoremove -y --purge >> "${LOG_FILE}" 2>&1 || true
dpkg --list | awk '/^rc/ {print $2}' | xargs -r dpkg --purge >> "${LOG_FILE}" 2>&1 || true
log "OK: limpeza de kernels/pacotes obsoletos e configurações residuais concluída"

# Rotação de logs de manutenção (mantém últimos 8)
ls -1t "${LOG_DIR}"/maintenance-*.log 2>/dev/null | tail -n +9 | xargs -r rm -f --

if [ -f /var/run/reboot-required ] || [ "${FORCE_REBOOT}" = "true" ]; then
  log "Reboot necessário detectado — executando CHECKPOINT limpo no PostgreSQL..."
  if [ -n "${APP_DIR}" ] && command -v docker >/dev/null 2>&1; then
    (
      cd -P "${APP_DIR}"
      docker compose -p sig-v2 \
        -f docker-compose.yml \
        -f docker-compose.prod.yml \
        -f docker-compose.oci.yml \
        exec -T db sh -lc 'psql -U "${POSTGRES_USER:-sgi}" -d "${POSTGRES_DB:-sgi}" -c "CHECKPOINT;"'
    ) >> "${LOG_FILE}" 2>&1 || log "AVISO: CHECKPOINT não pôde ser executado (container db inativo ou indisponível)."
  fi
  sync
  log "Agendando reinício gracioso da VM em 1 minuto (containers retornarão via restart: unless-stopped)."
  shutdown -r +1 "SGI v2 biweekly maintenance reboot" >> "${LOG_FILE}" 2>&1
else
  log "Nenhum reboot pendente (/var/run/reboot-required ausente). Encerrando sem downtime."
fi
