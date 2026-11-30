# Secret files for deploy/compose.prod.yml (create on the server, never in Git)

Directory `${MC_SECRETS_DIR}` (e.g. `/etc/maaducare/secrets`), `chmod 0700`, files `chmod 0400`, owned by root.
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
