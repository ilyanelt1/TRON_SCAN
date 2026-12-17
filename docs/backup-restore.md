# PostgreSQL backup and restore

Run these commands from the repository root with Docker Compose available and the database
service running. Backups are custom-format PostgreSQL dumps and are written to the host, not
inside the database container.

## Create a backup

```bash
bash scripts/backup_postgres.sh
```

By default, the script creates a timestamped file under `backups/`. You can choose a destination:

```bash
bash scripts/backup_postgres.sh /secure/path/tronscan.dump
```

The script verifies the archive with `pg_restore --list`, sets owner-only file permissions
(`0600`), and refuses to overwrite an existing backup. The `backups/` directory is ignored by
Git; keep copies on a separate disk or encrypted remote storage as well.

## Restore a backup

Restore is destructive: database objects included in the archive replace their current versions.
The script validates the archive and database connection first, asks for the literal confirmation
`RESTORE`, stops the API and worker, restores in a single transaction, then starts the services
again.

```bash
bash scripts/restore_postgres.sh backups/tronscan-YYYYMMDDTHHMMSSZ.dump
```

For a controlled non-interactive restore, pass `--yes` only after independently verifying the
backup path and target database:

```bash
bash scripts/restore_postgres.sh --yes /secure/path/tronscan.dump
```

The script restarts the API and worker even when the restore command fails after they were stopped.
It does not delete the backup file. Keep the original until the restored instance has been checked.

## Recovery check

After a successful restore:

1. Check `docker compose ps` and wait for the API health check to become healthy.
2. Open `http://localhost:8000/health/ready`; it should return `"status": "ready"`.
3. Check `GET /api/v1/wallets` and confirm that tracked wallets are present.
4. Query a known wallet's transaction/transfer history and compare it with the state before backup.
5. Check worker logs with `docker compose logs --tail=100 worker`.

A database dump contains wallet addresses and locally collected transaction data. Protect it as
private operational data, restrict access, and encrypt it when storing it off the host. Never put
backup files or database credentials in Git.


## Deployment configuration safety

Before using a private VPN/interface address for the API, generate a unique database password and
validate the Compose environment:

```bash
openssl rand -hex 32
# Put the generated value in POSTGRES_PASSWORD in .env.
chmod 600 .env
python -m scripts.check_private_config --env-file .env
```

The check rejects wildcard binds and globally routable IP addresses. A non-loopback private
interface bind also requires a database password of at least 32 characters. PostgreSQL remains
internal to the Compose network and has no published host port. This does not add API
authentication: keep access restricted to trusted private network clients.


## Automated backup/restore integration test

Every CI run also starts an isolated PostgreSQL 17 Compose stack, applies the current Alembic
migrations, seeds one wallet plus a transaction, transfer and both sync checkpoints, and creates a
backup with the same scripts used by an operator. CI then deletes the wallet (including its
dependent records), restores the archive, and verifies that the wallet, details, transfer and
checkpoints are back and that the API/worker service containers have restarted.

This integration test uses a disposable database and never connects to a developer's or deployed
TRON_SCAN database. It complements, but does not replace, keeping off-host backups for a real
deployment.
