#!/bin/bash
# Build the image (web UI and server) and (re)start the container.  Run on the server:
#   cd /srv/ArborealAnimation/server && ./rebuildAndRun.sh
set -e
cd "$(dirname "$0")"
docker compose build &&
docker compose up -d --remove-orphans
