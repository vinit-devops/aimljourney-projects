#!/bin/sh
# Runs inside the n8n container: import every workflow into an empty n8n, then run the named ones.
set -eu
n8n import:workflow --separate --input=/lab/workflow > /tmp/import.log 2>&1 || { cat /tmp/import.log; exit 1; }
for id in "$@"; do
  if ! n8n execute --id "$id" > /tmp/run.log 2>&1; then
    tail -c 3000 /tmp/run.log
    echo "workflow $id failed"
    exit 1
  fi
done
