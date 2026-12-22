#!/usr/bin/env bash
# Start a throwaway Postgres and Redis without Docker. Usage: scripts/services.sh /path/to/data
set -euo pipefail
D="${1:-/tmp/forgetproof}"; PG="$(ls -d /usr/lib/postgresql/*/bin | tail -1)"
mkdir -p "$D"; RUN=""; [ "$(id -u)" = 0 ] && { chown postgres "$D"; RUN="runuser -u postgres --"; }
[ -d "$D/pg" ] || $RUN "$PG/initdb" -D "$D/pg" -U forgetproof --auth=trust -E UTF8 --locale=C >/dev/null
$RUN "$PG/pg_ctl" -D "$D/pg" status >/dev/null || $RUN "$PG/pg_ctl" -D "$D/pg" -o "-p 5544 -c listen_addresses=127.0.0.1 -k $D" -l "$D/pg.log" -w start
psql -h 127.0.0.1 -p 5544 -U forgetproof -d postgres -tc "SELECT 1 FROM pg_database WHERE datname='forgetproof'" | grep -q 1 || createdb -h 127.0.0.1 -p 5544 -U forgetproof forgetproof
redis-server --port 6399 --bind 127.0.0.1 --save "" --daemonize yes >/dev/null
