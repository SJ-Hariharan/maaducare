# Secret files for deploy/compose.prod.yml (create on the server, never in Git)

Directory `${MC_SECRETS_DIR}` (e.g. `/etc/maaducare/secrets`), owned by root. Compose bind-mounts these files
with their **host** ownership and mode (no uid/gid/mode remapping outside Swarm), and the containers do not run
as root, so the files must be group-readable by gid 10001 (the app user's group, also used by redis and
prometheus in `compose.prod.yml`):
```bash
sudo groupadd --gid 10001 maaducare-secrets 2>/dev/null || true
sudo chown root:10001 /etc/maaducare/secrets && sudo chmod 0750 /etc/maaducare/secrets
sudo chown root:10001 /etc/maaducare/secrets/* && sudo chmod 0440 /etc/maaducare/secrets/*
sudo chown root:root /etc/maaducare/secrets/pg_password && sudo chmod 0400 /etc/maaducare/secrets/pg_password
```
Generate random values on the server, for example `python3 -c "import secrets;print(secrets.token_urlsafe(48))"`.

| File | Content |
|---|---|
| `mc_secret_key` | random, ≥ 32 characters (JWT + signed-media key) |
| `pg_password` | random database password, ≥ 24 characters |
| `mc_database_url` | `postgresql+psycopg://maaducare:<pg_password>@db:5432/maaducare` (managed DB: add `?sslmode=verify-full` and set `MC_DATABASE_REQUIRE_TLS=true`) |
| `redis_acl` | `user default off` newline `user maaducare on ><redis_password> ~* &* +@all -flushall -flushdb -config -debug -shutdown -module` |
| `mc_redis_url` | `redis://maaducare:<redis_password>@redis:6379/0` |
| `redis_healthcheck_url` | same as `mc_redis_url` |
| `mc_s3_secret_access_key` | storage secret key, or an empty-but-present placeholder line `unused` when using an instance role (and leave `MC_S3_ACCESS_KEY_ID` unset) |
| `mc_weather_api_key` | paid weather API key, or `unused` with `MC_WEATHER_PROVIDER=disabled` |
| `mc_metrics_token` | random, ≥ 32 characters (Prometheus scraper bearer token) |
| `mc_backup_key` | output of `python -m app.cli generate-backup-key`; keep a second copy in the organisation's secret manager — without it backups cannot be restored |

Rotation: see docs/OPERATIONS.md "Secret rotation" (`MC_SECRET_KEY_PREVIOUS` allows a grace period).
