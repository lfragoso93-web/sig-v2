#!/usr/bin/env bash
set -euo pipefail
umask 022

# SGI v2 — Install Daily Encrypted Off-Site Backup Systemd Timer (Phase 2B)
# Configura timer systemd diário que invoca scripts/oci_offsite_backup_sync.sh --execute
# usando variáveis mantidas exclusivamente em /etc/sgi-offsite-backup.env (chmod 600).

MODE="dry-run"
APP_DIR_OVERRIDE=""
ENV_FILE="/etc/sgi-offsite-backup.env"

usage() {
  cat <<'EOF'
Uso: sudo bash scripts/oci_offsite_backup_install_timer.sh [--dry-run | --apply] [--app-dir PATH]

Pré-requisito para --apply:
  Criar /etc/sgi-offsite-backup.env (chmod 600, fora do Git) definindo:
    SGI_OFFSITE_TARGET=oci (ou r2)
    SGI_BACKUP_AGE_RECIPIENT_FILE=/etc/sgi-backup-age.pub (ou SGI_BACKUP_GPG_RECIPIENT)
    SGI_OFFSITE_OCI_BUCKET=... (ou SGI_OFFSITE_RCLONE_REMOTE=...)
EOF
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --dry-run) MODE="dry-run" ;;
    --apply) MODE="apply" ;;
    --app-dir)
      shift
      [ "$#" -gt 0 ] || { echo "[oci-offsite-timer] ERRO: --app-dir requer um caminho." >&2; exit 2; }
      APP_DIR_OVERRIDE="$1"
      ;;
    -h|--help) usage; exit 0 ;;
    *) echo "[oci-offsite-timer] ERRO: argumento desconhecido: $1" >&2; usage >&2; exit 2 ;;
  esac
  shift
done

log() { printf '[oci-offsite-timer] %s\n' "$1"; }
fail() { printf '[oci-offsite-timer] ERRO: %s\n' "$1" >&2; exit 1; }

if [ -n "${APP_DIR_OVERRIDE}" ]; then
  APP_DIR="$(realpath -e -- "${APP_DIR_OVERRIDE}")"
elif [ -d "/opt/sig-v2" ]; then
  APP_DIR="$(realpath -e -- "/opt/sig-v2")"
elif [ -d "/opt/sgi-v2" ]; then
  APP_DIR="$(realpath -e -- "/opt/sgi-v2")"
else
  fail "diretório da aplicação não encontrado em /opt/sig-v2 ou /opt/sgi-v2"
fi

SYNC_SCRIPT="${APP_DIR}/scripts/oci_offsite_backup_sync.sh"
[ -f "${SYNC_SCRIPT}" ] || fail "script não encontrado: ${SYNC_SCRIPT}"

SERVICE_PATH="/etc/systemd/system/sgi-offsite-backup.service"
TIMER_PATH="/etc/systemd/system/sgi-offsite-backup.timer"

if [ "${MODE}" = "dry-run" ]; then
  log "[dry-run] Validaria ${ENV_FILE} (modo 600, não symlink)."
  log "[dry-run] Criaria ${SERVICE_PATH} e ${TIMER_PATH} (diário às 05:30 UTC / 02:30 BRT)."
  exit 0
fi

[ "$(id -u)" -eq 0 ] || fail "--apply requer execução como root (use sudo)"
[ -f "${ENV_FILE}" ] && [ ! -L "${ENV_FILE}" ] || fail "${ENV_FILE} ausente ou symlink (crie com chmod 600 antes do --apply)"
PERM="$(stat -c '%a' "${ENV_FILE}")"
[ "${PERM}" = "600" ] || fail "${ENV_FILE} deve ter permissão 600 (atual: ${PERM})"

cat > "${SERVICE_PATH}" <<EOF
[Unit]
Description=SGI v2 Encrypted Off-Site Backup Sync
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
Nice=15
IOSchedulingClass=idle
Environment=SGI_APP_DIR=${APP_DIR}
EnvironmentFile=${ENV_FILE}
ExecStart=/usr/bin/env bash ${SYNC_SCRIPT} --execute
EOF

cat > "${TIMER_PATH}" <<'EOF'
[Unit]
Description=Run SGI v2 Encrypted Off-Site Backup Sync daily

[Timer]
OnCalendar=*-*-* 05:30:00 UTC
RandomizedDelaySec=15m
Persistent=true

[Install]
WantedBy=timers.target
EOF

chmod 0644 "${SERVICE_PATH}" "${TIMER_PATH}"
systemctl daemon-reload
systemctl enable --now sgi-offsite-backup.timer
log "OK: timer diário sgi-offsite-backup.timer habilitado"
