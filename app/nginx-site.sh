#!/bin/sh
# Writes the nginx site config at container start: HTTPS when a Let's Encrypt cert for
# $DOMAIN is mounted at /etc/letsencrypt, plain HTTP otherwise (local docker runs).
set -e
CERT="/etc/letsencrypt/live/$DOMAIN"

# Which sources the browser may load from: this site, Google sign-in (as Google documents it) and Google Fonts.
# Stops an injected script from running, which matters because the sign-in token lives in local storage.
CSP="default-src 'self'; script-src 'self' https://accounts.google.com/gsi/client; \
style-src 'self' 'unsafe-inline' https://accounts.google.com/gsi/style https://fonts.googleapis.com; \
font-src 'self' https://fonts.gstatic.com; img-src 'self' data: blob: https://*.googleusercontent.com; \
frame-src https://accounts.google.com/gsi/; connect-src 'self' https://accounts.google.com/gsi/; \
base-uri 'self'; form-action 'self'; frame-ancestors 'none'"

APP='
    client_max_body_size 256k;  # every request is held in memory, and only the uploads below need more
    add_header Content-Security-Policy "'"$CSP"'" always;
    add_header X-Content-Type-Options nosniff always;
    add_header X-Frame-Options DENY always;
    add_header Referrer-Policy strict-origin-when-cross-origin always;
    root /usr/share/nginx/html;
    gzip on;
    gzip_types application/javascript application/json text/css image/svg+xml;
    location / {
        expires -1;  # the page names the current script files, so browsers check for a newer one each time
        try_files $uri $uri/ /index.html;
    }
    # Every build names these after their content. A missing one is a 404, not the page, so an old tab knows to reload.
    location /assets/ {
        expires 1y;
        try_files $uri =404;
    }
    location = /manifest.webmanifest {
        default_type application/manifest+json;  # missing from nginx mime.types; lets phones install the site
    }
    # Per-IP rate limits: slow password guessing and protect the AI quota (429 when exceeded).
    location /api/auth/ {
        limit_req zone=auth burst=30 nodelay;  # a whole campus can share one IP
        proxy_pass http://api;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
    }
    # Opening the sign-in page asks for this, so it must not use up the sign-in attempts of a shared network.
    location = /api/auth/config {
        limit_req zone=api burst=40 nodelay;
        proxy_pass http://api;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
    }
    # Only the server itself may trigger jobs such as the weekly email.
    location /api/internal/ {
        return 404;
    }
    location ~ ^/api/(resumes/[^/]+/feedback|applications/[^/]+/(tailor|interview|interview/[0-9]+/answer)|learning-plan/plan)$ {
        limit_req zone=ai burst=10 nodelay;
        proxy_pass http://api;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_read_timeout 120s;
    }
    location ~ ^/api/(upload-resume/|jobs/[^/]+/upload-candidates)$ {
        client_max_body_size 12m;  # the backend accepts resumes up to 10 MB
        limit_req zone=api burst=40 nodelay;
        proxy_pass http://api;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_read_timeout 300s;  # scanned CVs are read one at a time, so an upload may wait for another
    }
    location /api/ {
        limit_req zone=api burst=40 nodelay;
        proxy_pass http://api;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_read_timeout 300s;  # re-scoring a long tracker, or deleting a job with many applicants
    }'

ZONES='server_tokens off;  # no nginx version in headers or error pages
limit_req_zone $binary_remote_addr zone=auth:10m rate=10r/m;
limit_req_zone $binary_remote_addr zone=ai:10m rate=30r/m;  # per-user daily AI cap is enforced by the backend
limit_req_zone $binary_remote_addr zone=api:10m rate=10r/s;
limit_req_status 429;
# Docker gives the backend a new address when it restarts. Asked every 5 seconds, because nginx on its own looks it up
# only when it loads, and then answers 502 until somebody reloads it.
resolver 127.0.0.11 valid=5s;
resolver_timeout 3s;  # also the wait before asking again when no backend was found; the usual 30 s would add to every restart
upstream api {
    zone api_up 64k;
    server backend:8001 resolve;
}'

if [ -n "$DOMAIN" ] && [ -f "$CERT/fullchain.pem" ]; then
  cat > /etc/nginx/conf.d/default.conf <<EOF
$ZONES
server {
    listen 80;
    return 301 https://$DOMAIN\$request_uri;
}
server {
    listen 443 ssl;
    http2 on;
    server_name $DOMAIN;
    ssl_certificate $CERT/fullchain.pem;
    ssl_certificate_key $CERT/privkey.pem;
    ssl_protocols TLSv1.2 TLSv1.3;
    add_header Strict-Transport-Security "max-age=31536000" always;
$APP
}
EOF
  echo "nginx-site: HTTPS for $DOMAIN"
else
  printf '%s\nserver {\n    listen 80;\n%s\n}\n' "$ZONES" "$APP" > /etc/nginx/conf.d/default.conf
  echo "nginx-site: HTTP only (no certificate for '$DOMAIN')"
fi
