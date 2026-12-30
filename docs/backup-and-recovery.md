# Backup and recovery

Backups need `pg_dump` and `pg_restore` in the same major version as the server, or newer. If they are not on the path, set `PG_BIN` to their folder. The Docker image does not contain them. Run backups from a machine or job that has them, or use the host's backups.

## Back up

```
python manage.py backup_databases backups/
python manage.py backup_databases backups/ --only gogully
```

This writes one archive for each database and checks that it can be read. Copy the files to private storage in another location. They contain customer data. Back up the photo bucket with its own versioning.

Suggested schedule: every day, kept for 30 days, and before each release.

## Restore

```
python manage.py restore_database gogully backups/gogully-<time>.dump oms_gogully_restored
```

The command creates a new database. It refuses a name that already exists, so it cannot overwrite live data.

1. Restore into a new name.
2. Point a test copy of the application to it. Check orders, stock and pending COD.
3. Change `BRAND_GOGULLY_DATABASE_URL` and restart all processes.
4. Keep the damaged database until the cause is known.

Brands are independent. Restoring one does not affect another. Orders made after the backup are not in it.

## Practice

Restore one brand every quarter and write down the time it took. A rehearsal on sample data restored 38 tables with identical content.
