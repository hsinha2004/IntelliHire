#!/bin/sh
# Deploy the latest main on the server: ~/IntelliHire/ops/deploy.sh
# A new backend starts next to the old one and takes over only once it answers. So visitors see no gap while it loads its
# models (about 20 seconds), and a version that does not start is removed while the old one keeps running. Only nginx
# restarts, for a second or two.
set -eu
cd "$(dirname "$0")/.."
git pull --ff-only
sudo docker compose build
# The site config is written when nginx starts, so a mistake in it would only show once the old one is gone.
sudo docker compose run --rm --no-deps -T frontend nginx -t </dev/null

old="$(sudo docker compose ps -aq backend)"
if [ -n "$old" ]; then
  sudo docker compose up -d --no-deps --no-recreate --scale backend=$(($(echo "$old" | wc -l) + 1)) backend
  new="$(sudo docker compose ps -aq backend | grep -vxF "$old")"
  waited=0
  until sudo docker exec "$new" python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8001/api/', timeout=5)" 2>/dev/null; do
    waited=$((waited + 5))
    if [ "$waited" -gt "${MAX_WAIT:-300}" ]; then
      sudo docker logs --tail 40 "$new" 2>&1 || true
      sudo docker rm -f "$new" >/dev/null
      echo "DEPLOY FAILED: the new backend did not start (its log is above). The old version is still running." >&2
      exit 1
    fi
    sleep 5
  done
  # nginx asks for the backends' addresses every 5 seconds; a reload is quicker, first to add the new one, then to forget the old one.
  sudo docker compose exec -T frontend nginx -s reload </dev/null || true
  sudo docker stop -t 45 $old >/dev/null  # longer than STATUS_EMAIL_DELAY, so emails waiting for Undo still go out
  sudo docker rm $old >/dev/null
  sudo docker rename "$new" intellihire-backend-1  # the name the other scripts and notes use
  sudo docker compose exec -T frontend nginx -s reload </dev/null || true
fi

sudo docker compose up -d --remove-orphans
if ! curl -fsSk --retry 15 --retry-delay 2 --retry-all-errors --max-time 10 https://localhost/api/ | grep -q IntelliHire; then
  echo "DEPLOY FAILED: the site does not answer. See: sudo docker compose logs --tail 40 frontend" >&2
  exit 1
fi
sudo docker image prune -f >/dev/null
sudo docker builder prune -f >/dev/null  # unused build cache filled the 19 GB disk
sudo docker compose ps
