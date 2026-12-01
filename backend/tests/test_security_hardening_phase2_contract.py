import json
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[2]


def test_oci_host_hardening_script_is_safe_idempotent_and_preserves_ssh() -> None:
    script = (ROOT / "scripts" / "oci_host_hardening.sh").read_text(encoding="utf-8")

    assert 'MODE="dry-run"' in script
    assert 'if [ "${MODE}" = "apply" ] && [ "$(id -u)" -ne 0 ]' in script
    assert "unattended-upgrades" in script
    assert 'Unattended-Upgrade::Automatic-Reboot "false";' in script
    assert 'data["live-restore"] = True' in script
    assert 'data["no-new-privileges"] = True' in script
    assert 'log_opts.setdefault("max-size", "10m")' in script
    assert 'log_opts.setdefault("max-file", "3")' in script
    assert 'apply_perm "${APP_DIR}/.env" "600" "file"' in script
    assert 'apply_perm "${APP_DIR}/.cloudflared/tunnel-token" "400" "file"' in script
    assert "sgi-host-security-audit.timer" in script
    assert "sgi-host-security-audit.service" in script
    assert "lynis" in script
    assert "/etc/sysctl.d/99-sgi-hardening.conf" in script
    assert "net.ipv4.ip_forward = 0" not in script
    assert "/etc/security/limits.d/99-sgi-coredump.conf" in script
    assert "/etc/modprobe.d/99-sgi-blacklist.conf" in script
    assert "auditd" in script
    assert "/etc/audit/rules.d/99-sgi-baseline.rules" in script
    assert "libpam-pwquality" in script
    assert "acct" in script

    # SSH e volumes destrutivos permanecem estritamente fora de escopo nesta fase
    assert "/etc/ssh/sshd_config" not in script
    assert "systemctl restart ssh" not in script
    assert "compose down -v" not in script
    assert "volume prune" not in script


def test_oci_host_security_audit_script_is_readonly_and_covers_host_controls() -> None:
    script = (ROOT / "scripts" / "oci_host_security_audit.sh").read_text(encoding="utf-8")

    assert "umask 077" in script
    assert ":(80|443|8000|5432|6379)$" in script
    assert "Default: deny (incoming)" in script
    assert 'Unattended-Upgrade "1"' in script
    assert "/etc/docker/daemon.json" in script
    assert 'check_perm "${APP_DIR}/.env" "600"' in script
    assert 'check_perm "${APP_DIR}/.cloudflared/tunnel-token" "400"' in script
    assert "lynis audit system --quick --no-colors" in script
    assert "LYNIS_RC=$?" in script
    assert "fail_check \"Lynis falhou" in script
    assert 'elif [ "${LYNIS_WARNS}" -gt 0 ]; then' in script
    assert 'warn "Lynis concluído com alertas' in script
    assert 'if [ "${ENV_PERM}" = "600" ] && [ "${ENV_OWNER}" = "0" ]; then' in script
    assert "SGI_AUDIT_EMAIL_TO" in script
    assert "SGI_AUDIT_NOTIFY_ON_OK" in script
    assert "ssl.create_default_context()" in script
    assert "2>&1 <<'PY'" in script
    assert "tail -n +9 | xargs -r rm -f --" in script


def test_oci_offsite_backup_sync_script_verifies_checksum_and_encrypts_with_public_key() -> None:
    script = (ROOT / "scripts" / "oci_offsite_backup_sync.sh").read_text(encoding="utf-8")

    assert "umask 077" in script
    assert 'MODE="dry-run"' in script
    assert "sha256sum -c database.dump.sha256" in script
    assert "SGI_BACKUP_AGE_RECIPIENT_FILE" in script
    assert "SGI_BACKUP_GPG_RECIPIENT" in script
    assert "age -R" in script
    assert "oci os object put" in script
    assert "rclone copyto" in script
    assert 'trap \'rm -rf -- "${TMP_WORK}"\' EXIT' in script
    assert "compose down -v" not in script


def test_oci_cloud_init_includes_phase2_host_hardening_defaults() -> None:
    cloud_init = yaml.safe_load(
        (ROOT / "docs" / "deployment" / "oci-cloud-init.yaml").read_text(encoding="utf-8")
    )

    packages = set(cloud_init["packages"])
    assert {"ufw", "unattended-upgrades", "lynis"}.issubset(packages)

    files_by_path = {entry["path"]: entry["content"] for entry in cloud_init["write_files"]}
    assert "/etc/apt/apt.conf.d/20auto-upgrades" in files_by_path
    assert 'Automatic-Reboot "false"' in files_by_path["/etc/apt/apt.conf.d/51sgi-unattended-upgrades"]

    daemon_cfg = json.loads(files_by_path["/etc/docker/daemon.json"])
    assert daemon_cfg["live-restore"] is True
    assert daemon_cfg["no-new-privileges"] is True
    assert daemon_cfg["log-driver"] == "json-file"
    assert daemon_cfg["log-opts"]["max-size"] == "10m"
    assert daemon_cfg["log-opts"]["max-file"] == "3"


def test_ci_validates_phase2_shell_scripts_and_runbooks_document_baselines() -> None:
    ci_source = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    for script_path in (
        "scripts/oci_host_hardening.sh",
        "scripts/oci_host_security_audit.sh",
        "scripts/oci_offsite_backup_sync.sh",
    ):
        assert script_path in ci_source

    cf_runbook = (
        ROOT / "docs" / "deployment" / "oci-cloudflare-tunnel-runbook.md"
    ).read_text(encoding="utf-8")
    assert "Cloudflare Free Edge Hardening Baseline" in cf_runbook
    assert "min_tls_version`: `1.2`" in cf_runbook
    assert "always_use_https`: `on`" in cf_runbook
    assert "email_obfuscation`: `off`" in cf_runbook
    assert "http_ratelimit" in cf_runbook
    assert "tunnel_health_event" in cf_runbook
    assert "dos_attack_l7" in cf_runbook

    host_runbook = (
        ROOT / "docs" / "deployment" / "oci-host-hardening-runbook.md"
    ).read_text(encoding="utf-8")
    assert "scripts/oci_host_hardening.sh --dry-run" in host_runbook
    assert "scripts/oci_host_hardening.sh --apply" in host_runbook
    assert "scripts/oci_host_security_audit.sh" in host_runbook
    assert "scripts/oci_offsite_backup_sync.sh" in host_runbook
    assert "Fase 2B" in host_runbook
