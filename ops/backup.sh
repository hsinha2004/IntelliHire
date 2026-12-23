#!/bin/sh
# Nightly backup of the database and uploaded PDFs, keeping the newest 7.
# Installed in root's crontab (log: see README):  30 2 * * * /home/ubuntu/IntelliHire/ops/backup.sh
# A failed run is counted like any failed outside call, so the owner's weekly email (OWNER_EMAIL) tells about it.
set -eu
umask 077  # backups hold every CV and password hash: readable by their owner only
cd "$(dirname "$0")/.."
DIR="${BACKUP_DIR:-/home/ubuntu/backups}"
mkdir -p "$DIR"
FILE="$DIR/intellihire-$(date +%F).tar.gz"
finish() {
  status=$?
  rm -f "$FILE.part"  # a failed run (a full disk, say) must not leave its half-written file behind
  [ "$status" = 0 ] || docker compose exec -T backend python -c "from core import note_failure; note_failure('backup', 'the nightly backup failed, see backup.log')" </dev/null || true
}
trap finish EXIT
docker compose exec -T backend python backup.py > "$FILE.part"
mv "$FILE.part" "$FILE"
ls -1t "$DIR"/intellihire-*.tar.gz | tail -n +8 | xargs -r rm --
# Off-server copy, so losing the instance does not lose the backups too. Set BACKUP_S3_URI=s3://bucket/path in .env;
# needs the aws CLI and an instance role allowed to s3:PutObject there.
S3="$(sed -n 's/^BACKUP_S3_URI=//p' .env 2>/dev/null || true)"
PATH="$PATH:/snap/bin"  # the aws CLI from snap is there, and cron's PATH leaves it out
if [ -n "$S3" ]; then aws s3 cp --only-show-errors "$FILE" "${S3%/}/"; fi
echo "$(date -Is) backup ok: $FILE ($(du -h "$FILE" | cut -f1))"
