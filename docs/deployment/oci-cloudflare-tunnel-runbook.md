# SGI v2 OCI Cloudflare Tunnel Runbook

Status: validated on the OCI E2 Micro lab on 2026-08-25.

Goal: publish SGI v2 through Cloudflare Tunnel without exposing OCI inbound app ports.

Handoff template:

- `docs/deployment/oci-cloudflare-handoff-template.md`

## 1. Current Lab State

- Public hostname: `sgi.lfconsultoria.dpdns.org`.
- Tunnel service target: `http://frontend:80`.
- SSH-over-tunnel was removed for this lab stage; the tunnel serves only the web app.
- Browser access to `https://sgi.lfconsultoria.dpdns.org` is working through Cloudflare.
- `CORS_ORIGINS` on the VM-local `.env` must match `https://sgi.lfconsultoria.dpdns.org`.
- `VITE_API_URL` remains empty so the frontend uses same-origin `/api`.

## 2. Decisions

- Cloudflare Tunnel is the only public web entrypoint.
- OCI NSG remains without inbound `80/443`.
- Frontend nginx listens only inside Docker on `frontend:80`.
- Backend listens only inside Docker on `backend:8000`.
- Cloudflare tunnel token is stored only in the VM-local `.env`.

## 3. Cloudflare Setup

In Cloudflare Zero Trust:

1. Create a tunnel for SGI v2.
2. Choose Docker connector instructions.
3. Create a public hostname for the app.
4. Route the hostname to the local service:

```text
http://frontend:80
```

5. Copy only the tunnel token to the VM `.env`:

```env
CLOUDFLARE_TUNNEL_TOKEN=<vm-local-token>
```

Do not copy the token into Git, issues, docs, shell history snippets, screenshots, or support tickets.

After setup, fill `docs/deployment/oci-cloudflare-handoff-template.md` with hostname and status only. Do not paste the token into the template.

## 4. DNS And App Environment

Set the production hostname in `.env`:

```env
CORS_ORIGINS=https://sgi.lfconsultoria.dpdns.org
VITE_API_URL=
```

Expected behavior:

- Browser loads the frontend from the Cloudflare hostname.
- Frontend calls `/api`.
- Nginx proxies `/api` to `backend:8000` inside Docker.
- No public OCI port receives web traffic.

## 5. Compose Validation

Before starting the stack:

```bash
cd /opt/sgi-v2
docker compose -f docker-compose.yml -f docker-compose.prod.yml -f docker-compose.oci.yml config > /tmp/sgi-compose-rendered.yml
grep -n "published:" /tmp/sgi-compose-rendered.yml || true
grep -n "cloudflared:" /tmp/sgi-compose-rendered.yml
```

Expected:

- No `published:` entries for `backend`.
- No `published:` entries for `frontend`.
- `cloudflared` service is present.

## 6. Tunnel Startup Check

After app start:

```bash
cd /opt/sgi-v2
docker compose -f docker-compose.yml -f docker-compose.prod.yml -f docker-compose.oci.yml logs cloudflared --tail=150
```

Expected:

- Tunnel authenticates successfully.
- Tunnel connection is established.
- No token value appears in copied logs.

## 7. Public Smoke Checks

From the operator machine:

```bash
curl -I https://sgi.lfconsultoria.dpdns.org
curl -f https://sgi.lfconsultoria.dpdns.org/api/health
```

Expected:

- Frontend returns HTTP success.
- `/api/health` returns HTTP success through nginx.

## 8. OCI Security Recheck

After tunnel works, verify OCI still has no public app ingress:

- NSG `sgi-prod-vm-nsg` has no ingress rules.
- Default Security List is not broadened.
- No Load Balancer exists.
- No reserved public IP exists.
- No NAT Gateway exists.

NO-GO:

- Opening OCI ingress `80` or `443` to work around tunnel errors.
- Re-adding SSH service to the Cloudflare Tunnel without an explicit security review.
- Publishing backend/frontend host ports in Compose.
- Exposing PostgreSQL, Redis, or backend publicly.
- Committing the tunnel token.

## 9. Cloudflare Free Edge Hardening Baseline (Applied 2026-12-01)

Zone: `lfconsultoria.dpdns.org` (plan: Free Website). Applied and verified via Cloudflare API on 2026-12-01:

### 9.1 SSL/TLS, HSTS and CSP Compatibility

- `ssl`: `full`
- `always_use_https`: `on`
- `min_tls_version`: `1.2`
- `tls_1_3`: `on`
- `automatic_https_rewrites`: `on`
- `security_header.strict_transport_security`: `enabled: true`, `max_age: 31536000`, `nosniff: true`, `include_subdomains: false`, `preload: false`
- `email_obfuscation`: `off` (prevents `/cdn-cgi/scripts/...` injection conflicting with strict `script-src 'self'` CSP)
- `rocket_loader`: `off` (must stay disabled to preserve React/Vite SPA and strict CSP)

### 9.2 WAF Custom Rules (`http_request_firewall_custom`, 5/5 Free rules)

1. `SGI: Block common vulnerability scanners and sensitive paths` (`block`) — blocks `/.env`, `/.git`, `/wp-`, `phpmyadmin`, `.php`, `/actuator`, `xmlrpc`.
2. `SGI: Block unused HTTP methods` (`block`) — allows only `GET`, `POST`, `PUT`, `PATCH`, `DELETE`, `OPTIONS`, `HEAD` on `sgi.lfconsultoria.dpdns.org`.
3. `SGI: Block malformed auth requests` (`block`) — blocks empty `User-Agent`, `HTTP/1.0`, or methods outside `GET`/`POST`/`OPTIONS` targeting `/api/v1/auth/*`.
4. `SGI: Challenge high threat score traffic` (`managed_challenge`) — challenges `cf.threat_score gt 10`.
5. `SGI: Managed Challenge for traffic outside Brazil (except GET /api/health)` (`managed_challenge`) — challenges `ip.src.country ne "BR"` except read-only `GET /api/health` (preserves access when travelling or using VPN without hard-blocking while allowing external uptime probes).

### 9.3 Edge Rate Limiting, Cache Bypass, Bots and Alerts

- **Rate Limiting (`http_ratelimit`, 1/1 Free rule):** `POST /api/v1/auth/*` on `sgi.lfconsultoria.dpdns.org` capped at `10 req / 10s` per `(cf.colo.id, ip.src)` → `block` for 10s (complements FastAPI `SlowAPI`).
- **Cache Bypass (`http_request_cache_settings`):** explicit `cache: false` for `/api/*` and `/index.html` on `sgi.lfconsultoria.dpdns.org`.
- **Bots:** `ai_bots_protection: block`, `browser_check: on`, `security_level: medium`.
- **Bot Fight Mode (`fight_mode`):** intentionally kept `false` (`enable_js: false`) because Cloudflare JavaScript Detections injects an inline `<script>` incompatible with static `script-src 'self'` CSP without per-request nonces.
- **Email Notifications (Free):**
  - `SGI Production Tunnel Health Alert` (`tunnel_health_event` scoped to production tunnel `sgi`);
  - `SGI HTTP DDoS Attack Alert` (`dos_attack_l7`).
- **External Uptime Monitor (Free):** `.github/workflows/uptime-monitor.yml` probes `GET https://sgi.lfconsultoria.dpdns.org/api/health` every 15 minutes (validating Cloudflare Edge + HSTS + Tunnel + Nginx proxy + FastAPI + PostgreSQL + Redis, with 1 retry after 20s to avoid deploy-swap noise) and automatically opens/comments/closes a GitHub Issue on outage/recovery.
