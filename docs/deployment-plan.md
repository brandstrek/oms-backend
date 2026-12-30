# Deployment guide

Nothing has been deployed. The storefront stays on Vercel.

## What is needed

- A host for containers that runs three processes from one image: web, worker and scheduler
- PostgreSQL with two databases: control and GoGully
- Redis
- An S3-compatible bucket, private
- HTTPS at a proxy that sets `X-Forwarded-Proto`

Any container host with these parts is suitable. Nginx is not required: WhiteNoise serves static files and the host's proxy handles HTTPS.

| Process | Command |
| --- | --- |
| Web | The image default (Gunicorn) |
| Worker | `celery -A config worker --concurrency=2` |
| Scheduler | `celery -A config beat`. Run exactly one |

## First release

1. Set the variables in `.env.example`.
2. `python manage.py check --deploy`
3. `python manage.py create_databases`, only if the host did not create them
4. `python manage.py migrate_all`
5. `python manage.py create_owner <username>`
6. Start the processes. Check `/healthz/`.

## Each release

1. CI passes and builds the image.
2. `backup_databases`
3. `migrate_all`, or one brand at a time with `--brand`
4. Replace web, then worker and scheduler.

Write migrations that the previous version can still run with. Then rollback is a start of the previous image. If data is damaged, follow [backup-and-recovery.md](backup-and-recovery.md).

## Database connections

Each web thread can hold one connection for each database: processes × threads × (brands + 1). The default of 2 × 4 with one brand can hold 16. Keep the total below the server's limit, or use a pooler in transaction mode with `DB_CONN_MAX_AGE=0`.

## Monitoring

- Logs are JSON lines with the time, brand and request ID. Send them to the host's log service.
- Alert on `level=ERROR` and on a failing `/healthz/`.
- An error tracker is not included. Choose one with the host.
