import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


def test_oci_ssh_hardening_script_enforces_antilockout_and_preserves_port() -> None:
    script = (ROOT / "scripts" / "oci_ssh_hardening.sh").read_text(encoding="utf-8")

    assert 'MODE="dry-run"' in script
    assert "authorized_keys" in script
    assert "ssh-keygen -l -f" in script
    assert "check_strict_modes_path" in script
    assert "00-sgi-hardening.conf" in script
    assert "ALLOW_USERS_LINES" in script
    assert "trava anti-lockout" in script
    assert "PermitRootLogin no" in script
    assert "PasswordAuthentication no" in script
    assert "KbdInteractiveAuthentication no" in script
    assert "AuthenticationMethods publickey" in script
    assert "MaxAuthTries 3" in script
    assert "LogLevel VERBOSE" in script
    assert "MaxSessions 2" in script
    assert "TCPKeepAlive no" in script
    assert "Compression no" in script
    assert "X11Forwarding no" in script
    assert "AllowTcpForwarding no" in script
    assert "AllowUsers ${ALLOW_USER}" in script
    assert "if ! sshd -t; then" in script
    assert "sshd -T -C" in script
    assert 'grep -Fixq "${required_setting}"' in script
    assert "rollback_dropin" in script
    assert "systemctl reload ssh" in script
    assert "sshguard" in script

    # Não altera porta SSH nem toca em Docker/volumes
    assert not re.search(r"^\s*Port\s+\d+", script, re.MULTILINE)
    assert "compose down -v" not in script


def test_oci_offsite_backup_install_timer_enforces_mode_600_env_file() -> None:
    script = (ROOT / "scripts" / "oci_offsite_backup_install_timer.sh").read_text(
        encoding="utf-8"
    )

    assert 'MODE="dry-run"' in script
    assert 'ENV_FILE="/etc/sgi-offsite-backup.env"' in script
    assert '[ "${PERM}" = "600" ]' in script
    assert "sgi-offsite-backup.service" in script
    assert "sgi-offsite-backup.timer" in script
    assert "oci_offsite_backup_sync.sh --execute" in script


def test_oci_host_security_audit_checks_phase2b_ssh_and_sshguard() -> None:
    script = (ROOT / "scripts" / "oci_host_security_audit.sh").read_text(encoding="utf-8")

    assert "/etc/ssh/sshd_config.d/00-sgi-hardening.conf" in script
    assert "permitrootlogin no" in script
    assert "passwordauthentication no" in script
    assert "allowtcpforwarding no" in script
    assert "systemctl is-active --quiet sshguard" in script


def test_ci_validates_phase2b_scripts_and_all_actions_remain_sha_pinned() -> None:
    ci_source = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "scripts/oci_ssh_hardening.sh" in ci_source
    assert "scripts/oci_offsite_backup_install_timer.sh" in ci_source
    assert "scripts/oci_host_maintenance.sh" in ci_source

    for wf_path in sorted((ROOT / ".github" / "workflows").glob("*.yml")):
        wf_text = wf_path.read_text(encoding="utf-8")
        for match in re.finditer(r"uses:\s*([^\s#]+)", wf_text):
            ref = match.group(1).rsplit("@", 1)[-1]
            assert re.fullmatch(r"[0-9a-f]{40}", ref), (
                f"{wf_path.name} uses unpinned action reference: {match.group(1)}"
            )


def test_oci_host_maintenance_script_and_biweekly_timer_contract() -> None:
    maint = (ROOT / "scripts" / "oci_host_maintenance.sh").read_text(encoding="utf-8")
    hardening = (ROOT / "scripts" / "oci_host_hardening.sh").read_text(encoding="utf-8")

    assert 'MODE="dry-run"' in maint
    assert "unattended-upgrade" in maint
    assert "/var/run/reboot-required" in maint
    assert 'psql -U "${POSTGRES_USER:-sgi}" -d "${POSTGRES_DB:-sgi}" -c "CHECKPOINT;"' in maint
    assert 'shutdown -r +1 "SGI v2 biweekly maintenance reboot"' in maint
    assert "compose down -v" not in maint

    assert "sgi-host-maintenance.timer" in hardening
    assert "OnCalendar=*-*-01,15 06:00:00 UTC" in hardening
    assert "Persistent=false" in hardening


def test_runbook_documents_phase2b_ssh_and_offsite_timer() -> None:
    runbook = (
        ROOT / "docs" / "deployment" / "oci-host-hardening-runbook.md"
    ).read_text(encoding="utf-8")

    assert "scripts/oci_ssh_hardening.sh --dry-run" in runbook
    assert "scripts/oci_ssh_hardening.sh --apply" in runbook
    assert "scripts/oci_offsite_backup_install_timer.sh --dry-run" in runbook
    assert "scripts/oci_offsite_backup_install_timer.sh --apply" in runbook
    assert "OCI_SSH_PORT" in runbook
