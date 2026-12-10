#!/bin/bash
set -e
until pg_isready -h db -U postgres; do
  echo "Ожидаем мастер..."
  sleep 2
done
pg_ctl stop -D "$PGDATA"
rm -rf "$PGDATA"/*
pg_basebackup -h db -U replicator -D "$PGDATA" -P -Xs -R
pg_ctl start -D "$PGDATA"
