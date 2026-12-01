#!/usr/bin/env bash
set -euo pipefail
umask 022

# SGI v2 — OCI Production SSH Hardening (Phase 2B)
# Escopo:
#   - Hardening do OpenSSH em /etc/ssh/sshd_config.d/00-sgi-hardening.conf
#     (precedência first-match do OpenSSH sobre 50-cloud-init.conf / 60-cloudimg-settings.conf)
#   - Trava anti-lockout obrigatória: valida chaves públicas reais com `ssh-keygen -l -f`
#   - Validação obrigatória com `sshd -t` e conferência dos valores efetivos via `sshd -T`,
#     com rollback automático em caso de erro ou divergência
#   - Instalação e ativação do `sshguard` (proteção leve contra brute-force SSH)
#
# NÃO altera:
#   - Porta SSH configurada (preserva compatibilidade com OCI_SSH_PORT no deploy-oci.yml)
#   - Chaves autorizadas (authorized_keys) ou regras UFW existentes
#   - Containers ou volumes Docker

MODE="dry-run"
ALLOW_USER="${SUDO_USER:-ubuntu}"
SKIP_SSHGUARD="false"

usage() {
  cat <<'EOF'
Uso: sudo bash scripts/oci_ssh_hardening.sh [--dry-run | --apply] [--allow-user USER] [--skip-sshguard]

Opções:
  --dry-run          Exibe validações e arquivo planejado sem modificar o host (padrão).
  --apply            Aplica o drop-in OpenSSH (com rollback automático se `sshd -t` ou `sshd -T` falhar) e ativa sshguard.
  --allow-user USER  Usuário único permitido no SSH (padrão: SUDO_USER ou ubuntu).
  --skip-sshguard    Não instala/habilita o pacote sshguard.
EOF
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --dry-run) MODE="dry-run" ;;
    --apply) MODE="apply" ;;
    --allow-user)
      shift
      [ "$#" -gt 0 ] || { echo "[oci-ssh-hardening] ERRO: --allow-user requer um nome de usuário." >&2; exit 2; }
      ALLOW_USER="$1"
      ;;
    --skip-sshguard) SKIP_SSHGUARD="true" ;;
    -h|--help) usage; exit 0 ;;
    *) echo "[oci-ssh-hardening] ERRO: argumento desconhecido: $1" >&2; usage >&2; exit 2 ;;
  esac
  shift
done

log() { printf '[oci-ssh-hardening] %s\n' "$1"; }
fail() { printf '[oci-ssh-hardening] ERRO: %s\n' "$1" >&2; exit 1; }

if ! printf '%s' "${ALLOW_USER}" | grep -Eq '^[a-z_][a-z0-9_-]{0,31}$'; then
  fail "nome de usuário inválido para AllowUsers: ${ALLOW_USER}"
fi
if [ "${ALLOW_USER}" = "root" ]; then
  fail "PermitRootLogin é desabilitado; escolha o usuário não-root de deploy (ex.: ubuntu)"
fi

PASSWD_LINE="$(getent passwd "${ALLOW_USER}" || true)"
[ -n "${PASSWD_LINE}" ] || fail "usuário não encontrado no sistema: ${ALLOW_USER}"
USER_UID="$(printf '%s' "${PASSWD_LINE}" | awk -F: '{print $3}')"
USER_HOME="$(printf '%s' "${PASSWD_LINE}" | awk -F: '{print $6}')"
[ -d "${USER_HOME}" ] || fail "diretório home não encontrado para ${ALLOW_USER}: ${USER_HOME}"

SSH_DIR="${USER_HOME}/.ssh"
AUTH_KEYS="${SSH_DIR}/authorized_keys"
[ -d "${SSH_DIR}" ] && [ ! -L "${SSH_DIR}" ] || fail "trava anti-lockout: ${SSH_DIR} ausente ou symlink"
[ -f "${AUTH_KEYS}" ] && [ ! -L "${AUTH_KEYS}" ] || fail "trava anti-lockout: ${AUTH_KEYS} ausente ou symlink"
command -v ssh-keygen >/dev/null 2>&1 || fail "trava anti-lockout: binário 'ssh-keygen' não encontrado"

# OpenSSH StrictModes rejeita authorized_keys se HOME, .ssh ou authorized_keys
# tiverem dono inesperado ou escrita para grupo/outros (mode & 022 != 0).
check_strict_modes_path() {
  local target="$1"
  local owner_uid mode_octal mode_dec
  owner_uid="$(stat -c '%u' "${target}")"
  if [ "${owner_uid}" != "${USER_UID}" ] && [ "${owner_uid}" != "0" ]; then
    fail "trava anti-lockout (StrictModes): dono inesperado em ${target} (uid=${owner_uid}, esperado=${USER_UID} ou 0)"
  fi
  mode_octal="$(stat -c '%a' "${target}")"
  mode_dec=$((8#${mode_octal}))
  if [ $((mode_dec & 0022)) -ne 0 ]; then
    fail "trava anti-lockout (StrictModes): ${target} possui escrita para grupo/outros (modo=${mode_octal})"
  fi
}

check_strict_modes_path "${USER_HOME}"
check_strict_modes_path "${SSH_DIR}"
check_strict_modes_path "${AUTH_KEYS}"

# Confirma que o próprio usuário permitido consegue ler authorized_keys
AUTH_MODE_DEC=$((8#$(stat -c '%a' "${AUTH_KEYS}")))
AUTH_OWNER_UID="$(stat -c '%u' "${AUTH_KEYS}")"
if [ "${AUTH_OWNER_UID}" = "${USER_UID}" ]; then
  [ $((AUTH_MODE_DEC & 0400)) -ne 0 ] || fail "trava anti-lockout (StrictModes): ${AUTH_KEYS} sem permissão de leitura para o dono"
else
  [ $((AUTH_MODE_DEC & 0004)) -ne 0 ] || fail "trava anti-lockout (StrictModes): ${AUTH_KEYS} (dono root) sem permissão de leitura para ${ALLOW_USER}"
fi

# Valida o material real das chaves públicas em authorized_keys (linha a linha)
# usando ssh-keygen -l -f para rejeitar entradas truncadas ou malformadas.
VALID_KEYS=0
TMP_KEY_LINE="$(mktemp)"
trap 'rm -f -- "${TMP_KEY_LINE}"' EXIT
while IFS= read -r raw_line || [ -n "${raw_line}" ]; do
  trimmed="$(printf '%s' "${raw_line}" | sed 's/^[[:space:]]*//;s/[[:space:]]*$//')"
  [ -z "${trimmed}" ] && continue
  case "${trimmed}" in
    \#*) continue ;;
  esac
  printf '%s\n' "${trimmed}" > "${TMP_KEY_LINE}"
  if ssh-keygen -l -f "${TMP_KEY_LINE}" >/dev/null 2>&1; then
    VALID_KEYS=$((VALID_KEYS + 1))
  fi
done < "${AUTH_KEYS}"
rm -f -- "${TMP_KEY_LINE}"
trap - EXIT

[ "${VALID_KEYS}" -ge 1 ] || fail "trava anti-lockout: nenhuma chave pública SSH criptograficamente válida encontrada em ${AUTH_KEYS}"

log "Modo: ${MODE} | Usuário permitido: ${ALLOW_USER} | Chaves válidas confirmadas por ssh-keygen: ${VALID_KEYS}"

DROPIN_DIR="/etc/ssh/sshd_config.d"
DROPIN_FILE="${DROPIN_DIR}/00-sgi-hardening.conf"

render_config() {
  cat <<EOF
# Managed by SGI v2 scripts/oci_ssh_hardening.sh (Phase 2B)
# Prefixo 00- garante precedência first-match no OpenSSH sobre drop-ins de cloud-init.
# Porta SSH intencionalmente preservada para manter compatibilidade com OCI_SSH_PORT.
PermitRootLogin no
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitEmptyPasswords no
PubkeyAuthentication yes
AuthenticationMethods publickey
LogLevel VERBOSE
MaxAuthTries 3
MaxSessions 2
LoginGraceTime 30
TCPKeepAlive no
Compression no
X11Forwarding no
AllowTcpForwarding no
AllowAgentForwarding no
ClientAliveInterval 300
ClientAliveCountMax 2
AllowUsers ${ALLOW_USER}
EOF
}

if [ "${MODE}" = "dry-run" ]; then
  log "[dry-run] Gravaria ${DROPIN_FILE} com:"
  render_config
  if [ "${SKIP_SSHGUARD}" = "false" ]; then
    log "[dry-run] Instalaria e habilitaria sshguard."
  fi
  log "[dry-run] Validaria com 'sshd -t' e confirmaria precedência efetiva com 'sshd -T' antes de recarregar o serviço SSH."
  exit 0
fi

[ "$(id -u)" -eq 0 ] || fail "--apply requer execução como root (use sudo)"
command -v sshd >/dev/null 2>&1 || fail "binário 'sshd' não encontrado"

mkdir -p "${DROPIN_DIR}"
BACKUP_FILE=""
if [ -f "${DROPIN_FILE}" ]; then
  BACKUP_FILE="$(mktemp)"
  cp -a "${DROPIN_FILE}" "${BACKUP_FILE}"
fi

rollback_dropin() {
  if [ -n "${BACKUP_FILE}" ] && [ -f "${BACKUP_FILE}" ]; then
    mv -f -- "${BACKUP_FILE}" "${DROPIN_FILE}"
  else
    rm -f -- "${DROPIN_FILE}"
  fi
}

render_config > "${DROPIN_FILE}"
chmod 0644 "${DROPIN_FILE}"

if ! sshd -t; then
  rollback_dropin
  fail "sshd -t falhou; alteração revertida automaticamente para evitar lockout"
fi

# Verifica que as diretivas críticas realmente prevaleceram na configuração efetiva
EFFECTIVE_SSHD="$(sshd -T -C "user=${ALLOW_USER},host=localhost,addr=127.0.0.1" 2>/dev/null || true)"
for required_setting in \
  "permitrootlogin no" \
  "passwordauthentication no" \
  "kbdinteractiveauthentication no" \
  "permitemptypasswords no" \
  "pubkeyauthentication yes" \
  "authenticationmethods publickey" \
  "loglevel verbose" \
  "maxsessions 2" \
  "tcpkeepalive no" \
  "compression no" \
  "x11forwarding no" \
  "allowtcpforwarding no" \
  "allowagentforwarding no" \
  "allowusers ${ALLOW_USER}"; do
  if ! printf '%s\n' "${EFFECTIVE_SSHD}" | grep -Fixq "${required_setting}"; then
    rollback_dropin
    fail "precedência efetiva não confirmada em sshd -T para '${required_setting}'; alteração revertida automaticamente"
  fi
done
# AllowUsers no OpenSSH acumula múltiplas ocorrências; exige linha única exatamente igual a ALLOW_USER
ALLOW_USERS_LINES="$(printf '%s\n' "${EFFECTIVE_SSHD}" | grep -E '^allowusers ' || true)"
if [ "${ALLOW_USERS_LINES}" != "allowusers ${ALLOW_USER}" ]; then
  rollback_dropin
  fail "lista efetiva de AllowUsers ampliada por outra diretiva (${ALLOW_USERS_LINES}); alteração revertida automaticamente"
fi

[ -n "${BACKUP_FILE}" ] && rm -f -- "${BACKUP_FILE}"
log "OK: ${DROPIN_FILE} validado com sshd -t e precedência efetiva confirmada via sshd -T"

if systemctl list-unit-files ssh.service >/dev/null 2>&1 && systemctl is-active --quiet ssh; then
  systemctl reload ssh
  log "OK: systemctl reload ssh concluído (sessão atual preservada)"
elif systemctl list-unit-files sshd.service >/dev/null 2>&1 && systemctl is-active --quiet sshd; then
  systemctl reload sshd
  log "OK: systemctl reload sshd concluído (sessão atual preservada)"
else
  fail "serviço ssh/sshd ativo não localizado para reload"
fi

if [ "${SKIP_SSHGUARD}" = "false" ]; then
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -qq
  apt-get install -y --no-install-recommends sshguard
  systemctl enable --now sshguard
  log "OK: sshguard instalado e ativo"
fi

log "IMPORTANTE: antes de encerrar esta sessão SSH, abra um segundo terminal e teste um novo login SSH com sua chave."
