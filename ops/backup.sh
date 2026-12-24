#!/bin/sh
# Nightly backup of the database and uploaded PDFs, keeping the newest 7.
# Installed in root's crontab (log: see README):  30 2 * * * /home/ubuntu/IntelliHire/ops/backup.sh
# A failed run emails OWNER_EMAIL right away, and is counted for the weekly summary too.
set -eu
umask 077  # backups hold every CV and password hash: readable by their owner only
cd "$(dirname "$0")/.."
DIR="${BACKUP_DIR:-/home/ubuntu/backups}"
FILE="$DIR/intellihire-$(date +%F).tar.gz"
finish() {
  status=$?
  rm -f "$FILE.part"  # a failed run (a full disk, say) must not leave its half-written file behind
  [ "$status" = 0 ] && return
  TELL="
import os
from core import note_failure, send_email
note_failure('backup', 'the nightly backup failed, see backup.log')
if os.getenv('OWNER_EMAIL'):
    send_email(os.environ['OWNER_EMAIL'], 'IntelliHire backup failed', '''The backup of $(date '+%d %B %Y, %H:%M %Z') failed, so today's data may have no copy.

The reason is in the last lines of $DIR/backup.log on the server. To try again, run: sudo $PWD/ops/backup.sh''')
"
  # A stopped backend is itself a reason for a failed backup, so then a container of its own sends the email.
  docker compose exec -T backend python -c "$TELL" </dev/null || docker compose run --rm --no-deps -T backend python -c "$TELL" </dev/null || true
}
trap finish EXIT
mkdir -p "$DIR"
docker compose exec -T backend python backup.py > "$FILE.part"
mv "$FILE.part" "$FILE"
ls -1t "$DIR"/intellihire-*.tar.gz | tail -n +8 | xargs -r rm --
# Off-server copy, so losing the instance does not lose the backups too. Set BACKUP_S3_URI=s3://bucket/path in .env;
# needs the aws CLI and an instance role allowed to s3:PutObject there.
S3="$(sed -n 's/^BACKUP_S3_URI=//p' .env 2>/dev/null || true)"
PATH="$PATH:/snap/bin"  # the aws CLI from snap is there, and cron's PATH leaves it out
if [ -n "$S3" ]; then aws s3 cp --only-show-errors "$FILE" "${S3%/}/"; fi
echo "$(date -Is) backup ok: $FILE ($(du -h "$FILE" | cut -f1))"
