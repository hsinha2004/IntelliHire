#!/bin/sh
# Nightly backup of the database and uploaded PDFs, keeping the newest 7.
# Installed in root's crontab:  30 2 * * * /home/ubuntu/IntelliHire/ops/backup.sh
set -eu
cd "$(dirname "$0")/.."
DIR="${BACKUP_DIR:-/home/ubuntu/backups}"
mkdir -p "$DIR"
FILE="$DIR/intellihire-$(date +%F).tar.gz"
docker compose exec -T backend python backup.py > "$FILE.part"
mv "$FILE.part" "$FILE"
ls -1t "$DIR"/intellihire-*.tar.gz | tail -n +8 | xargs -r rm --
echo "$(date -Is) backup ok: $FILE ($(du -h "$FILE" | cut -f1))"
