#!/bin/sh
# Weekly job email to opted-in candidates, or with "daily" the interview reminders and the summaries for recruiters.
# Runs inside the backend container so the loaded model is reused. Installed in root's crontab:
#   30 3 * * 1 /home/ubuntu/IntelliHire/ops/weekly-email.sh >> /home/ubuntu/backups/weekly-email.log 2>&1
#   0 3 * * * /home/ubuntu/IntelliHire/ops/weekly-email.sh daily >> /home/ubuntu/backups/weekly-email.log 2>&1
set -eu
cd "$(dirname "$0")/.."
JOB="${1:-weekly-digest}"
OUT="$(docker compose exec -T backend python -c "import urllib.request as u; print(u.urlopen(u.Request('http://127.0.0.1:8001/api/internal/$JOB', method='POST'), timeout=3000).read().decode())" </dev/null)" || {
  # counted like a failed backup, so the owner's weekly email tells about it
  docker compose exec -T backend python -c "from core import note_failure; note_failure('email job', '$JOB failed, see weekly-email.log')" </dev/null || true
  echo "$(date -Is) $JOB failed"
  exit 1
}
echo "$(date -Is) $OUT"
