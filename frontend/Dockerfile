# ── Stage 1: Build ────────────────────────────────────────────────────────────
FROM node:22-alpine AS build

WORKDIR /app

COPY package*.json ./

RUN npm ci

COPY . .

# VITE_API_URL vazio = usa proxy do nginx (/api/ -> backend:8000)
# Sobrescreve qualquer valor que possa estar no .env copiado acima
ARG VITE_API_URL=""
ENV VITE_API_URL=$VITE_API_URL

RUN npm run build

# ── Stage 2: Serve com Nginx ──────────────────────────────────────────────────
# Nginx 1.30.8-alpine corrige CVE-2026-42533 e CVE-2026-132779 reportadas pelo Trivy no runtime frontend.
FROM nginx:1.31.0-alpine AS runtime

# O nginx roda como usuário não-root (uid 101) na porta 80 sem file capabilities
# (setcap causa EPERM sob --cap-drop ALL + no-new-privileges:true); o bind na
# porta 80 é habilitado pelo sysctl net.ipv4.ip_unprivileged_port_start=80.
ARG SECURITY_REFRESH=2026-12-17
RUN echo "security-refresh=${SECURITY_REFRESH}" \
    && apk upgrade --no-cache \
    && apk add --no-cache \
        'libexpat>=2.8.5-r0' \
        'pcre2>=10.49-r0' \
    && rm /etc/nginx/conf.d/default.conf \
    && touch /var/run/nginx.pid \
    && chown -R nginx:nginx \
        /var/cache/nginx \
        /var/run/nginx.pid \
        /etc/nginx/conf.d \
        /usr/share/nginx/html

COPY --chown=nginx:nginx nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build --chown=nginx:nginx /app/dist /usr/share/nginx/html
RUN chmod 644 /etc/nginx/conf.d/default.conf

# Quando VITE_API_URL for uma origem absoluta cross-origin, autoriza apenas essa
# origem no connect-src da CSP (em todas as ocorrências do default.conf).
ARG VITE_API_URL=""
RUN case "$VITE_API_URL" in \
      http://*|https://*) \
        scheme="${VITE_API_URL%%://*}"; \
        rest="${VITE_API_URL#*://}"; \
        host="${rest%%/*}"; \
        case "$host" in \
          ""|*[!A-Za-z0-9._:-]*) ;; \
          *) sed -i "s|connect-src 'self';|connect-src 'self' ${scheme}://${host};|g" /etc/nginx/conf.d/default.conf ;; \
        esac ;; \
    esac

USER 101:101

EXPOSE 80

CMD ["nginx", "-g", "daemon off;"]
