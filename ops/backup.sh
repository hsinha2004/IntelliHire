#!/bin/sh
# Nightly backup of the database and uploaded PDFs, keeping the newest 7.
# Installed in root's crontab:  30 2 * * * /home/ubuntu/IntelliHire/ops/backup.sh
set -eu
umask 077  # backups hold every CV and password hash: readable by their owner only
cd "$(dirname "$0")/.."
DIR="${BACKUP_DIR:-/home/ubuntu/backups}"
mkdir -p "$DIR"
FILE="$DIR/intellihire-$(date +%F).tar.gz"
trap 'rm -f "$FILE.part"' EXIT  # a failed run (a full disk, say) must not leave its half-written file behind
docker compose exec -T backend python backup.py > "$FILE.part"
mv "$FILE.part" "$FILE"
ls -1t "$DIR"/intellihire-*.tar.gz | tail -n +8 | xargs -r rm --
# Off-server copy, so losing the instance does not lose the backups too. Set BACKUP_S3_URI=s3://bucket/path in .env;
# needs the aws CLI and an instance role allowed to s3:PutObject there.
S3="$(sed -n 's/^BACKUP_S3_URI=//p' .env 2>/dev/null)"
PATH="$PATH:/snap/bin"  # the aws CLI from snap is there, and cron's PATH leaves it out
if [ -n "$S3" ]; then aws s3 cp --only-show-errors "$FILE" "${S3%/}/"; fi
echo "$(date -Is) backup ok: $FILE ($(du -h "$FILE" | cut -f1))"
