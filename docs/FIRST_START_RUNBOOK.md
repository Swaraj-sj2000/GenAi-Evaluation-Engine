# First Start With The Worker Stopped

These are operator commands, not commands executed while preparing this document.
Use dedicated Bash terminals. Run each phase in order; stop on any error. Do not
start the worker, Celery beat, the whole Compose stack, or `eval_engine.service`.
The existing systemd unit starts every service, including the worker.

The old Docker volume `eval_engine_postgres_data` was confirmed to exist on
2026-12-02 (created 2026-06-08) and to be attached to `eval_engine-db-1`. Volume
existence alone does not verify its contents; the dump below is the first data
check. Do not remove volumes or run `down -v`, `volume prune`, or `system prune`.

All Compose commands use the explicit `eval_engine` project name so they reuse
that volume. The host database port is 127.0.0.1:5434 and HTTP is 127.0.0.1:80.
Container clients still use db:5432 and redis:6379.

## 1. Preflight

Terminal A: host, dedicated Bash shell; keep this terminal open for later phases.

```bash
set -Eeuo pipefail
umask 077
set +x
trap 'printf "STOP: phase failed at line %s; do not continue.\n" "$LINENO" >&2; exit 1' ERR
cd /home/swaraj/sj_code/Gen_ai_pro/lang_graph_pro/eval_engine
dc=(/usr/bin/docker compose -p eval_engine -f "$PWD/docker-compose.yml")
test -r .env.docker
"${dc[@]}" config --quiet
git status --short

if systemctl is-active --quiet eval_engine.service; then
  printf 'STOP: resolve systemd whole-stack automation before this procedure.\n' >&2
  exit 1
fi

guard_worker_stopped() {
  local worker_ids
  worker_ids=$("${dc[@]}" ps --status running -q worker)
  if [ -n "$worker_ids" ]; then
    printf 'STOP: worker is running. Do not continue.\n' >&2
    exit 1
  fi
}
guard_worker_stopped
running_services=$("${dc[@]}" ps --status running --services)
if [ -n "$(printf '%s\n' "$running_services" | sed '/^db$/d; /^$/d')" ]; then
  printf 'STOP: a non-database service is already running. Establish a maintenance window first.\n' >&2
  exit 1
fi

/usr/bin/docker volume inspect eval_engine_postgres_data --format 'volume={{.Name}} created={{.CreatedAt}}'
/usr/bin/docker inspect eval_engine-db-1 --format '{{range .Mounts}}{{if eq .Destination "/var/lib/postgresql/data"}}database volume={{.Name}}{{end}}{{end}}'
ss -ltn '( sport = :5434 or sport = :80 )'
```

Confirm the mounted volume is `eval_engine_postgres_data`. If either port belongs
to an unexpected application, stop here. If the volume or old database container
is missing, stop and investigate rather than creating an empty replacement.
Ensure no other automation, external worker, or database client can change this
project during the maintenance window. Do not print `.env.docker` or enable
shell tracing. Fix the systemd executable path separately; do not start its unit.
Review the working-tree changes before building: `compose build api` packages
the current files, including uncommitted changes from earlier work.

## 2. Start Only PostgreSQL And Make A Verified Backup

Terminal A: same host Bash shell, before API startup or migrations.

```bash
guard_worker_stopped
"${dc[@]}" up -d --no-deps --wait --wait-timeout 90 db
"${dc[@]}" exec -T db pg_isready -U eval_user -d eval_db

STAMP=$(date +%Y%m%dT%H%M%S)
mkdir -p backups
BACKUP_DIR="$PWD/backups/first-start-$STAMP"
mkdir "$BACKUP_DIR"
BACKUP="$BACKUP_DIR/eval_db.dump"
"${dc[@]}" exec -T db pg_dump -U eval_user -d eval_db -Fc > "$BACKUP.partial"
test -s "$BACKUP.partial"
"${dc[@]}" exec -T db pg_restore --list < "$BACKUP.partial" > "$BACKUP_DIR/archive.list"
test -s "$BACKUP_DIR/archive.list"
mv "$BACKUP.partial" "$BACKUP"
sha256sum "$BACKUP" > "$BACKUP.sha256"
sha256sum --check "$BACKUP.sha256"
printf 'Verified archive: %s\n' "$BACKUP"
```

Any failure stops the shell before API startup. Investigate dump authentication
errors instead of resetting database passwords or deleting the volume. The
archive contains application data, including password hashes; keep it private.
`pg_restore --list` verifies archive readability, not a complete restoration.
Copy a verified backup to separate storage before relying on it for recovery.

## 3. Start Redis, Build The API, Then Start API And Nginx

Terminal A: same host Bash shell. The API entrypoint applies migrations now,
after backup verification. Building an image does not start a container.

```bash
guard_worker_stopped
test -s "$BACKUP"
sha256sum --check "$BACKUP.sha256"
"${dc[@]}" exec -T db pg_restore --list < "$BACKUP" > /dev/null
"${dc[@]}" up -d --no-deps --wait --wait-timeout 60 redis
"${dc[@]}" build api
"${dc[@]}" up -d --no-deps --wait --wait-timeout 120 api
"${dc[@]}" exec -T api test -r /app/tools/inspect_eval_queue.py
"${dc[@]}" up -d --no-deps --wait --wait-timeout 60 nginx
guard_worker_stopped
"${dc[@]}" ps -a
```

Only db, redis, api and nginx should be running. Do not use an untargeted `up`
command. A failing migration or API healthcheck is a stop condition. Do not start
Nginx manually to work around an unhealthy API.
The previously built API image (2026-10-08) predates the queue inspector and does
not contain it. The build above is required; the Dockerfile now rejects an image
without the readable inspector, and the post-start check verifies its presence.

## 4. Inspect Work Before Any Future Worker Start

Terminal A: same host Bash shell. This command does not start a worker, consume
tasks, purge Redis, or call Gemini.

```bash
guard_worker_stopped
"${dc[@]}" exec -T api python tools/inspect_eval_queue.py
```

The report includes the default Celery queue, priority queues 3/6/9, unacknowledged
messages that may be redelivered, and up to 20 samples per queue. Samples contain
only recognized task kinds and integer run IDs, never full task payloads.
Evaluation and regression tasks may call Gemini unless a usable score is cached.
Unknown/unreadable tasks also require investigation. A zero count is only a
snapshot: the API or another producer can enqueue more work afterward. This
runbook never authorizes a worker start. Redis currently has no named persistent
volume in Compose; stop/recreate operations are not a durable queue-backup plan.

## 5. HTTP Checks And Container Memory

Terminal B: second host Bash terminal. These requests do not use a credential.

```bash
set -Eeuo pipefail
cd /home/swaraj/sj_code/Gen_ai_pro/lang_graph_pro/eval_engine
dc=(/usr/bin/docker compose -p eval_engine -f "$PWD/docker-compose.yml")
curl --fail --silent --show-error --max-time 10 http://127.0.0.1/health
curl --fail --silent --show-error --max-time 10 http://127.0.0.1/ready
curl --fail --silent --show-error --max-time 10 http://127.0.0.1/docs > /dev/null
curl --fail --silent --show-error --max-time 10 http://127.0.0.1/openapi.json > /dev/null
worker_ids=$("${dc[@]}" ps --status running -q worker)
test -z "$worker_ids"
mapfile -t container_ids < <("${dc[@]}" ps --status running -q db redis api nginx)
test "${#container_ids[@]}" -eq 4
/usr/bin/docker stats --no-stream --format 'table {{.Name}}\t{{.MemUsage}}\t{{.CPUPerc}}' "${container_ids[@]}"
```

`/health` should return status ok; `/ready` should report PostgreSQL and Redis
connected. Swagger UI is http://127.0.0.1/docs and the schema is
http://127.0.0.1/openapi.json, both on port 80. No local GPU is required. Record
the measured RAM before adding load beside Ollama; there are no memory limits.

## 6. Guarded Rollback

Use rollback if migration/startup verification fails. Stop application traffic,
keep the worker stopped, and restore into a NEW database. The original database
and volume remain intact. Never automatically downgrade a live schema.

Terminal A: same host Bash shell with BACKUP still pointing to the verified dump.

```bash
guard_worker_stopped
"${dc[@]}" stop nginx api
test -s "$BACKUP"
sha256sum --check "$BACKUP.sha256"
"${dc[@]}" exec -T db pg_restore --list < "$BACKUP" > /dev/null
read -r -p 'Type RESTORE INTO NEW DATABASE to continue: ' rollback_confirmation
if [ "$rollback_confirmation" != 'RESTORE INTO NEW DATABASE' ]; then
  printf 'Rollback cancelled; application remains stopped.\n'
  exit 1
fi
ROLLBACK_DB="eval_restore_$(date +%Y%m%d_%H%M%S)"
"${dc[@]}" exec -T db createdb -U eval_user -O eval_user "$ROLLBACK_DB"
"${dc[@]}" exec -T db pg_restore -U eval_user -d "$ROLLBACK_DB" --exit-on-error --single-transaction --no-owner --no-privileges < "$BACKUP"
"${dc[@]}" exec -T db psql -X -v ON_ERROR_STOP=1 -U eval_user -d "$ROLLBACK_DB" -c 'SELECT current_database(), count(*) FROM information_schema.tables WHERE table_schema = '\''public'\'';'
printf 'Restored database: %s. API and Nginx remain stopped.\n' "$ROLLBACK_DB"
```

If restoration fails, stop and retain both databases for investigation. To serve
the restored data later, first choose application code/image compatible with its
schema, then securely change only the database name in `.env.docker`'s
DATABASE_URL to the printed restore name. Review the entrypoint's automatic
migrations before any restart: starting the new image would upgrade it again.
No restart or switch to the restored database is automatic in this runbook.

## 7. Stop Without Deleting Data

Terminal A: host Bash, same Compose array. This preserves containers and volumes.

```bash
"${dc[@]}" stop nginx api worker redis db
"${dc[@]}" ps -a
```

Keep backups and the named database volume. Avoid `down -v` and pruning. The
worker remains stopped throughout the procedure.
