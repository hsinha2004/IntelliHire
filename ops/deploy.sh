#!/bin/sh
# Deploy the latest main on the server: ~/IntelliHire/ops/deploy.sh
set -eu
cd "$(dirname "$0")/.."
git pull --ff-only
sudo docker compose up -d --build --remove-orphans
sudo docker image prune -f >/dev/null
sudo docker builder prune -f >/dev/null  # unused build cache filled the 19 GB disk
sudo docker compose ps
