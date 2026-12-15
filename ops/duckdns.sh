#!/bin/sh
# Points intellihire-app.duckdns.org at this server's current public IP (AWS gives a new one after a stop/start).
# The token lives in ~/.duckdns-token (chmod 600), never in the repo; it is fed to curl on stdin so `ps` never shows it.
# Installed in ubuntu's crontab:  */5 * * * * /home/ubuntu/IntelliHire/ops/duckdns.sh >> /home/ubuntu/backups/duckdns.log 2>&1
set -eu
printf 'url = "https://www.duckdns.org/update?domains=intellihire-app&token=%s&ip="\n' "$(cat "$HOME/.duckdns-token")" \
  | curl -fsS --max-time 30 -K - | sed "s/^/$(date -Is) /"
echo
