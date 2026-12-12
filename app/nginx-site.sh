#!/bin/sh
# Writes the nginx site config at container start: HTTPS when a Let's Encrypt cert for
# $DOMAIN is mounted at /etc/letsencrypt, plain HTTP otherwise (local docker runs).
set -e
CERT="/etc/letsencrypt/live/$DOMAIN"

APP='
    client_max_body_size 12m;  # backend accepts resumes up to 10 MB
    add_header X-Content-Type-Options nosniff always;
    add_header X-Frame-Options DENY always;
    add_header Referrer-Policy strict-origin-when-cross-origin always;
    root /usr/share/nginx/html;
    location / {
        try_files $uri $uri/ /index.html;
    }
    location /api/ {
        proxy_pass http://backend:8001/api/;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_read_timeout 120s;
    }'

if [ -n "$DOMAIN" ] && [ -f "$CERT/fullchain.pem" ]; then
  cat > /etc/nginx/conf.d/default.conf <<EOF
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
  printf 'server {\n    listen 80;\n%s\n}\n' "$APP" > /etc/nginx/conf.d/default.conf
  echo "nginx-site: HTTP only (no certificate for '$DOMAIN')"
fi
