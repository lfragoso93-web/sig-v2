#!/usr/bin/env bash
set -euo pipefail
umask 077

# SGI v2 — Encrypted Off-Site Backup Sync (Free Tier: OCI Object Storage 20GB ou Cloudflare R2 10GB)
# Criptografa localmente o backup pré-deploy mais recente validado (via chave pública `age` ou `gpg`)
# e envia somente o artefato criptografado + SHA-256 para armazenamento externo.
# Nunca altera ou remove backups locais nem toca no volume postgres_data.

MODE="dry-run"
APP_DIR_OVERRIDE="${SGI_APP_DIR:-}"
TARGET="${SGI_OFFSITE_TARGET:-oci}"

usage() {
  cat <<'EOF'
Uso: bash scripts/oci_offsite_backup_sync.sh [--dry-run | --execute] [--target oci|r2] [--app-dir DIR]

Variáveis de ambiente esperadas (armazenar fora do Git, ex.: /etc/sgi-offsite-backup.env com chmod 600):
  Criptografia (escolha uma — apenas chave PÚBLICA na VM!):
    SGI_BACKUP_AGE_RECIPIENT_FILE   Caminho para arquivo com chave pública `age` (recomendado)
    SGI_BACKUP_GPG_RECIPIENT        Fingerprint/e-mail da chave pública GPG importada

  Destino --target oci (OCI Object Storage Always Free 20 GB):
    SGI_OFFSITE_OCI_BUCKET          Nome do bucket OCI (ex.: sgi-prod-backups)
    SGI_OFFSITE_OCI_PREFIX          Prefixo de objeto (padrão: predeploy-backups)

  Destino --target r2 (Cloudflare R2 Free 10 GB via rclone):
    SGI_OFFSITE_RCLONE_REMOTE       Remote e bucket rclone (ex.: r2:sgi-prod-backups/predeploy-backups)
EOF
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --dry-run) MODE="dry-run" ;;
    --execute) MODE="execute" ;;
    --target)
      shift
      [ "$#" -gt 0 ] || { echo "[oci-offsite-backup] ERRO: --target requer oci ou r2." >&2; exit 2; }
      TARGET="$1"
      ;;
    --app-dir)
      shift
      [ "$#" -gt 0 ] || { echo "[oci-offsite-backup] ERRO: --app-dir requer um caminho." >&2; exit 2; }
      APP_DIR_OVERRIDE="$1"
      ;;
    -h|--help) usage; exit 0 ;;
    *) echo "[oci-offsite-backup] ERRO: argumento desconhecido: $1" >&2; usage >&2; exit 2 ;;
  esac
  shift
done

log() { printf '[oci-offsite-backup] %s\n' "$1"; }
fail() { printf '[oci-offsite-backup] ERRO: %s\n' "$1" >&2; exit 1; }

[ "${TARGET}" = "oci" ] || [ "${TARGET}" = "r2" ] || fail "target inválido: ${TARGET} (use oci ou r2)"

if [ -n "${APP_DIR_OVERRIDE}" ]; then
  APP_DIR="$(realpath -e -- "${APP_DIR_OVERRIDE}")"
elif [ -d "/opt/sig-v2" ]; then
  APP_DIR="$(realpath -e -- "/opt/sig-v2")"
elif [ -d "/opt/sgi-v2" ]; then
  APP_DIR="$(realpath -e -- "/opt/sgi-v2")"
else
  fail "diretório da aplicação não encontrado em /opt/sig-v2 ou /opt/sgi-v2"
fi

BACKUP_ROOT="${APP_DIR}/artifacts/oci-predeploy-backups"
[ -d "${BACKUP_ROOT}" ] && [ ! -L "${BACKUP_ROOT}" ] || fail "diretório de backups não encontrado: ${BACKUP_ROOT}"

LATEST_RUN="$(find "${BACKUP_ROOT}" -mindepth 1 -maxdepth 1 -type d -name 'run-*' -printf '%T@ %f\n' | sort -rn | head -n 1 | awk '{print $2}')"
[ -n "${LATEST_RUN}" ] || fail "nenhum diretório run-* encontrado em ${BACKUP_ROOT}"

RUN_DIR="${BACKUP_ROOT}/${LATEST_RUN}"
[ -f "${RUN_DIR}/database.dump" ] || fail "database.dump ausente em ${RUN_DIR}"
[ -f "${RUN_DIR}/database.dump.sha256" ] || fail "database.dump.sha256 ausente em ${RUN_DIR}"

log "Modo: ${MODE} | Target: ${TARGET} | Run selecionado: ${LATEST_RUN}"

# Valida integridade SHA-256 do dump antes de empacotar
(cd "${RUN_DIR}" && sha256sum -c database.dump.sha256 >/dev/null) || fail "falha na validação SHA-256 de ${RUN_DIR}/database.dump"
log "OK: integridade SHA-256 do dump local confirmada"

# Verifica método de criptografia assimétrica (apenas chave pública na VM)
CRYPTO_TOOL=""
if [ -n "${SGI_BACKUP_AGE_RECIPIENT_FILE:-}" ]; then
  [ -f "${SGI_BACKUP_AGE_RECIPIENT_FILE}" ] || fail "arquivo de chave pública age não encontrado"
  command -v age >/dev/null 2>&1 || fail "binário 'age' não instalado (apt install age)"
  CRYPTO_TOOL="age"
elif [ -n "${SGI_BACKUP_GPG_RECIPIENT:-}" ]; then
  command -v gpg >/dev/null 2>&1 || fail "binário 'gpg' não instalado"
  CRYPTO_TOOL="gpg"
else
  fail "defina SGI_BACKUP_AGE_RECIPIENT_FILE (recomendado) ou SGI_BACKUP_GPG_RECIPIENT"
fi

if [ "${TARGET}" = "oci" ]; then
  [ -n "${SGI_OFFSITE_OCI_BUCKET:-}" ] || fail "defina SGI_OFFSITE_OCI_BUCKET"
  command -v oci >/dev/null 2>&1 || fail "OCI CLI ('oci') não instalada"
  OBJECT_PREFIX="${SGI_OFFSITE_OCI_PREFIX:-predeploy-backups}"
else
  [ -n "${SGI_OFFSITE_RCLONE_REMOTE:-}" ] || fail "defina SGI_OFFSITE_RCLONE_REMOTE"
  command -v rclone >/dev/null 2>&1 || fail "rclone não instalado"
fi

EXT="age"
[ "${CRYPTO_TOOL}" = "gpg" ] && EXT="gpg"
ARTIFACT_NAME="sgi-v2-${LATEST_RUN}.tar.gz.${EXT}"

if [ "${MODE}" = "dry-run" ]; then
  log "[dry-run] Empacotaria ${RUN_DIR}, criptografaria com ${CRYPTO_TOOL} como ${ARTIFACT_NAME} e enviaria para ${TARGET}."
  exit 0
fi

TMP_WORK="$(mktemp -d)"
trap 'rm -rf -- "${TMP_WORK}"' EXIT

TAR_FILE="${TMP_WORK}/sgi-v2-${LATEST_RUN}.tar.gz"
ENC_FILE="${TMP_WORK}/${ARTIFACT_NAME}"
SHA_FILE="${ENC_FILE}.sha256"

tar -C "${BACKUP_ROOT}" -czf "${TAR_FILE}" "${LATEST_RUN}"

if [ "${CRYPTO_TOOL}" = "age" ]; then
  age -R "${SGI_BACKUP_AGE_RECIPIENT_FILE}" -o "${ENC_FILE}" "${TAR_FILE}"
else
  gpg --batch --yes --trust-model always --encrypt --recipient "${SGI_BACKUP_GPG_RECIPIENT}" --output "${ENC_FILE}" "${TAR_FILE}"
fi

rm -f -- "${TAR_FILE}"
(cd "${TMP_WORK}" && sha256sum "${ARTIFACT_NAME}" > "${SHA_FILE}")

if [ "${TARGET}" = "oci" ]; then
  oci os object put \
    --bucket-name "${SGI_OFFSITE_OCI_BUCKET}" \
    --name "${OBJECT_PREFIX}/${ARTIFACT_NAME}" \
    --file "${ENC_FILE}" \
    --force >/dev/null
  oci os object put \
    --bucket-name "${SGI_OFFSITE_OCI_BUCKET}" \
    --name "${OBJECT_PREFIX}/${ARTIFACT_NAME}.sha256" \
    --file "${SHA_FILE}" \
    --force >/dev/null
  log "OK: backup criptografado enviado para OCI Object Storage (${SGI_OFFSITE_OCI_BUCKET}/${OBJECT_PREFIX}/${ARTIFACT_NAME})"
else
  rclone copyto "${ENC_FILE}" "${SGI_OFFSITE_RCLONE_REMOTE}/${ARTIFACT_NAME}"
  rclone copyto "${SHA_FILE}" "${SGI_OFFSITE_RCLONE_REMOTE}/${ARTIFACT_NAME}.sha256"
  log "OK: backup criptografado enviado para R2 (${SGI_OFFSITE_RCLONE_REMOTE}/${ARTIFACT_NAME})"
fi
