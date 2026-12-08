from pathlib import Path

import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.middleware.security_headers import SecurityHeadersMiddleware


ROOT = Path(__file__).resolve().parents[2]


class _ComposeSafeLoader(yaml.SafeLoader):
    pass


_ComposeSafeLoader.add_constructor(
    "!reset",
    lambda loader, node: loader.construct_sequence(node)
    if isinstance(node, yaml.SequenceNode)
    else loader.construct_scalar(node),
)


def _load_yaml(relative_path: str) -> dict:
    return yaml.load(
        (ROOT / relative_path).read_text(encoding="utf-8"),
        Loader=_ComposeSafeLoader,
    )


def test_oci_compose_enforces_runtime_container_hardening() -> None:
    compose = _load_yaml("docker-compose.oci.yml")
    services = compose["services"]

    for name in ("db", "redis", "backend", "frontend", "cloudflared"):
        svc = services[name]
        assert "no-new-privileges:true" in svc["security_opt"]
        assert isinstance(svc["pids_limit"], int) and svc["pids_limit"] > 0
        assert svc.get("mem_limit"), f"{name} must define mem_limit"
        assert float(svc.get("cpus", 0)) > 0, f"{name} must define cpus"

    for name in ("redis", "backend", "frontend", "cloudflared"):
        svc = services[name]
        assert svc["read_only"] is True
        assert "ALL" in svc["cap_drop"]

    redis = services["redis"]
    assert redis["user"] == "redis"
    assert '--save ""' in redis["command"]
    assert any(entry.startswith("/data:") for entry in redis["tmpfs"])

    backend = services["backend"]
    assert set(backend["cap_add"]) == {"CHOWN", "FOWNER", "DAC_OVERRIDE"}
    assert backend["environment"]["PYTHONDONTWRITEBYTECODE"] == "1"
    assert backend["environment"]["HOME"] == "/tmp"
    assert any(entry.startswith("/tmp:") and "noexec" in entry for entry in backend["tmpfs"])

    frontend = services["frontend"]
    assert frontend["sysctls"]["net.ipv4.ip_unprivileged_port_start"] == 80
    assert any(entry.startswith("/var/cache/nginx:") for entry in frontend["tmpfs"])
    assert any(entry.startswith("/run:") for entry in frontend["tmpfs"])
    assert "healthcheck" in frontend

    base_compose = _load_yaml("docker-compose.yml")
    assert base_compose["services"]["frontend"]["sysctls"]["net.ipv4.ip_unprivileged_port_start"] == 80

    frontend_dockerfile_instructions = "\n".join(
        line
        for line in (ROOT / "frontend" / "Dockerfile").read_text(encoding="utf-8").splitlines()
        if not line.lstrip().startswith("#")
    )
    assert "setcap" not in frontend_dockerfile_instructions
    assert "connect-src 'self' ${scheme}://${host};" in frontend_dockerfile_instructions

    cloudflared = services["cloudflared"]
    assert not cloudflared["image"].endswith(":latest")
    assert cloudflared["depends_on"]["frontend"]["condition"] == "service_healthy"


def test_nginx_conf_sets_hsts_and_hardened_csp_on_root_and_index() -> None:
    nginx = (ROOT / "frontend" / "nginx.conf").read_text(encoding="utf-8")

    assert nginx.count('Strict-Transport-Security "max-age=31536000; includeSubDomains"') >= 3
    assert nginx.count("add_header Content-Security-Policy ") >= 3
    assert "map $http_x_forwarded_proto $forwarded_proto" in nginx
    assert "proxy_set_header   X-Forwarded-Proto $forwarded_proto;" in nginx
    assert "'unsafe-eval'" not in nginx
    assert "object-src 'none'" in nginx
    assert "frame-ancestors 'none'" in nginx

    csp_lines = [
        line.strip()
        for line in nginx.splitlines()
        if "add_header Content-Security-Policy " in line
    ]
    assert len(csp_lines) >= 3
    for csp_line in csp_lines:
        directives: dict[str, set[str]] = {}
        policy = csp_line.split('"', 2)[1]
        for part in policy.split(";"):
            tokens = part.strip().split()
            if tokens:
                directives[tokens[0]] = set(tokens[1:])
        assert {"https://api.fontshare.com", "https://fonts.googleapis.com"}.issubset(
            directives["style-src"]
        )
        assert {"https://cdn.fontshare.com", "https://fonts.gstatic.com"}.issubset(
            directives["font-src"]
        )


def test_security_headers_middleware_omits_unsafe_eval_and_hardens_directives() -> None:
    mini_app = FastAPI()
    mini_app.add_middleware(SecurityHeadersMiddleware)

    @mini_app.get("/ping")
    async def ping() -> dict[str, bool]:
        return {"ok": True}

    client = TestClient(mini_app)
    response = client.get("/ping", headers={"X-Forwarded-Proto": "https"})
    assert response.status_code == 200
    assert "X-XSS-Protection" not in response.headers
    assert response.headers["Strict-Transport-Security"] == "max-age=31536000; includeSubDomains"
    csp = response.headers["Content-Security-Policy"]
    assert "'unsafe-eval'" not in csp
    assert "script-src 'self';" in csp
    assert "object-src 'none';" in csp
    assert "base-uri 'self';" in csp
    assert "form-action 'self';" in csp
    assert "frame-ancestors 'none';" in csp


def test_main_cors_uses_explicit_methods_and_headers() -> None:
    source = (ROOT / "backend" / "app" / "main.py").read_text(encoding="utf-8")

    assert 'allow_methods=["*"]' not in source
    assert 'allow_headers=["*"]' not in source
    assert '"GET"' in source and '"OPTIONS"' in source
    assert '"Authorization"' in source and '"Content-Type"' in source


def test_news_rss_parser_uses_defusedxml() -> None:
    source = (
        ROOT / "backend" / "app" / "services" / "asset_reports_and_news_service.py"
    ).read_text(encoding="utf-8")

    assert "import defusedxml.ElementTree as ET" in source
    assert "import xml.etree.ElementTree" not in source


def test_free_security_scan_workflows_and_dependabot_contracts() -> None:
    deep_scan = _load_yaml(".github/workflows/security-deep-scan.yml")
    deep_jobs = deep_scan["jobs"]
    assert deep_scan["permissions"]["issues"] == "write"
    for job_name in (
        "codeql",
        "trivy-repository-and-base-images",
        "trivy-backend-image",
        "trivy-frontend-image",
        "dependency-audits",
        "static-security-and-invariants",
        "security-alert-issue",
    ):
        assert job_name in deep_jobs

    ci_text = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "actions/dependency-review-action@" in ci_text
    assert ".github/dependency-review-config.yml" in ci_text
    assert "python -m app.doctor --all-static --format json" in ci_text
    assert "ruff check app" in ci_text
    assert "Smoke test hardened frontend container runtime" in ci_text

    import re

    for wf_path in sorted((ROOT / ".github" / "workflows").glob("*.yml")):
        wf_text = wf_path.read_text(encoding="utf-8")
        for match in re.finditer(r"uses:\s*([^\s#]+)", wf_text):
            ref = match.group(1).rsplit("@", 1)[-1]
            assert re.fullmatch(r"[0-9a-f]{40}", ref), (
                f"{wf_path.name} uses unpinned action reference: {match.group(1)}"
            )

    dependabot = _load_yaml(".github/dependabot.yml")
    ecosystems = {(u["package-ecosystem"], u["directory"]) for u in dependabot["updates"]}
    assert ("docker", "/backend") in ecosystems
    assert ("docker", "/frontend") in ecosystems
    assert ("docker-compose", "/") in ecosystems
    for update in dependabot["updates"]:
        assert update["target-branch"] == "stable-15jun"
        assert update["cooldown"]["default-days"] >= 7

    trivyignore = (ROOT / ".trivyignore").read_text(encoding="utf-8")
    for obsolete_cve in ("CVE-2026-42055", "CVE-2026-9256", "CVE-2026-49975"):
        assert obsolete_cve not in trivyignore
