#!/usr/bin/env bash
# Production-topology rehearsal on one machine with throwaway data (docs/DEPLOYMENT.md "Rehearsal").
# Builds the images, starts deploy/compose.prod.yml + compose.rehearsal.yml (TLS edge, web, api, worker,
# media-sandbox, PostgreSQL 16, Redis ACL, S3 with TLS+SSE, Prometheus), then checks:
#   config fail-closed checks · TLS edge · farmer upload → worker → isolated sandbox → S3 · metrics + alert rules ·
#   operator provisioning (CLI) · encrypted backup + verify · isolated restore-test · erasure + ledger export ·
#   disaster recovery (restore-apply into a NEW database and a NEW bucket, erasure re-applied) · data intact.
#
#   deploy/rehearsal/run.sh            # full run, leaves the stack up for inspection
#   deploy/rehearsal/run.sh down       # remove the stack, its volumes and the work directory
# Needs: Docker (Compose v2.24+), openssl, the backend venv (for smoke.py: httpx, numpy, opencv).
set -euo pipefail
ROOT=${REH_ROOT:-$(cd "$(dirname "$0")/../.." && pwd)}
export REH_DIR=${REH_DIR:-$ROOT/../maaducare-wt/rehearsal-work/run}
export REH_HTTPS_PORT=${REH_HTTPS_PORT:-8443}
P=${REH_PROJECT:-maaducare-rehearsal}
DOMAIN=maaducare.test
PY=${PY:-$ROOT/backend/.venv/bin/python}
dc() { docker compose -p "$P" -f "$ROOT/deploy/compose.prod.yml" -f "$ROOT/deploy/rehearsal/compose.rehearsal.yml" \
         --env-file "$REH_DIR/rehearsal.env" "$@"; }
step() { printf '\n=== %s\n' "$*"; }

if [[ "${1:-}" == down ]]; then
  [[ -f "$REH_DIR/rehearsal.env" ]] && dc --profile ops --profile monitoring down -v --remove-orphans || true
  rm -rf "$REH_DIR"; exit 0
fi

step "0. throwaway secrets, certificates and env in $REH_DIR"
mkdir -p "$REH_DIR"/{secrets,s3,backups,ledger}
rnd() { openssl rand -hex "${1:-24}"; }
S=$REH_DIR/secrets
if [[ ! -f $S/pg_password ]]; then
  PGPW=$(rnd); RPW=$(rnd); S3K=AK$(rnd 8); S3S=$(rnd)
  printf '%s' "$(rnd 32)" > $S/mc_secret_key
  printf '%s' "$PGPW" > $S/pg_password
  printf 'postgresql+psycopg://maaducare:%s@db:5432/maaducare' "$PGPW" > $S/mc_database_url
  printf 'user default off\nuser maaducare on >%s ~* &* +@all -flushall -flushdb -config -debug -shutdown -module\n' "$RPW" > $S/redis_acl
  printf 'redis://maaducare:%s@redis:6379/0' "$RPW" > $S/mc_redis_url; cp $S/mc_redis_url $S/redis_healthcheck_url
  printf '%s' "$S3S" > $S/mc_s3_secret_access_key
  printf 'unused' > $S/mc_weather_api_key
  printf '%s' "$(rnd 32)" > $S/mc_metrics_token
  "$PY" -c "import base64,os;print(base64.b64encode(os.urandom(32)).decode(),end='')" > $S/mc_backup_key
  cd "$REH_DIR/s3"
  openssl req -x509 -newkey rsa:2048 -nodes -days 3 -subj "/CN=maaducare rehearsal CA" -keyout ca.key -out ca.crt 2>/dev/null
  openssl req -newkey rsa:2048 -nodes -subj "/CN=s3.rehearsal.test" -keyout s3.key -out s3.csr 2>/dev/null
  printf 'subjectAltName=DNS:s3.rehearsal.test\n' > ext
  openssl x509 -req -in s3.csr -CA ca.crt -CAkey ca.key -CAcreateserial -days 3 -extfile ext -out s3.crt 2>/dev/null
  printf '{"identities":[{"name":"app","credentials":[{"accessKey":"%s","secretKey":"%s"}],"actions":["Admin","Read","Write","List","Tagging"]}]}' "$S3K" "$S3S" > s3.json
  printf '[s3.sse]\nkek = "%s"\n[jwt.filer_signing]\nkey = "%s"\n' "$(rnd 32)" "$(rnd 16)" > security.toml
  printf '[default]\ns3 =\n    addressing_style = path\n' > aws_config
  rm -f ca.key s3.csr ext; cd "$ROOT"
  cat > "$REH_DIR/rehearsal.env" <<EOF
MC_DOMAIN=$DOMAIN
MC_ACME_EMAIL=rehearsal@$DOMAIN
MC_CORS_ORIGINS=["https://$DOMAIN:$REH_HTTPS_PORT"]
MC_IMAGE_API=maaducare-api:rehearsal
MC_IMAGE_WEB=maaducare-web:rehearsal
MC_SECRETS_DIR=$S
MC_BACKUP_HOST_DIR=$REH_DIR/backups
MC_S3_BUCKET=maaducare-media
MC_S3_REGION=ap-south-1
MC_S3_ENDPOINT_URL=https://s3.rehearsal.test
MC_S3_ACCESS_KEY_ID=$S3K
MC_S3_SSE=AES256
MC_WEATHER_PROVIDER=disabled
# Rehearsal placeholders ONLY: not a real organisation, contact or counsel approval.
MC_DATA_FIDUCIARY_NAME=Rehearsal placeholder organisation (not real)
MC_GRIEVANCE_CONTACT_EMAIL=grievance@$DOMAIN
MC_PRIVACY_NOTICE_REVIEWED=true
REH_DIR=$REH_DIR
REH_HTTPS_PORT=$REH_HTTPS_PORT
EOF
fi
chmod -R a+rX "$REH_DIR"   # Docker Desktop bind mounts keep host ownership; containers run as other uids
chmod 777 "$REH_DIR/backups"
sed 's/^\temail {\$MC_ACME_EMAIL}$/&\n\tlocal_certs/' "$ROOT/deploy/Caddyfile" > "$REH_DIR/Caddyfile"
grep -q local_certs "$REH_DIR/Caddyfile"

step "1. build images (reuses the layer cache)"
docker build -q -t maaducare-api:rehearsal "$ROOT/backend"
docker build -q -t maaducare-web:rehearsal "$ROOT/frontend"
dc config -q

step "2. fail-closed: the production image refuses to start with an unsafe configuration"
if docker run --rm -e MC_ENV=production maaducare-api:rehearsal python -m app.cli check-config >/dev/null 2>&1; then
  echo "FAIL production check-config accepted an empty configuration"; exit 1; fi
echo "PASS empty production configuration refused"

step "3. object store + bucket"
dc up -d s3
for i in $(seq 1 30); do
  dc run --rm --no-deps -T --entrypoint python migrate -c "
import boto3,sys
c=boto3.client('s3',endpoint_url='https://s3.rehearsal.test',aws_access_key_id='$(sed -n 's/^MC_S3_ACCESS_KEY_ID=//p' "$REH_DIR/rehearsal.env")',aws_secret_access_key=open('/run/secrets/mc_s3_secret_access_key').read().strip(),region_name='ap-south-1')
for b in ('maaducare-media','maaducare-dr'):
    try: c.create_bucket(Bucket=b,CreateBucketConfiguration={'LocationConstraint':'ap-south-1'})
    except c.exceptions.BucketAlreadyOwnedByYou: pass
print('buckets ready')" 2>/dev/null && break || sleep 3
done

step "4. start the stack (migrate → api → worker, sandbox, web, edge, prometheus)"
dc --profile monitoring up -d
for i in $(seq 1 60); do [[ "$(docker inspect -f '{{.State.Health.Status}}' "$P-api-1" 2>/dev/null)" == healthy ]] && break; sleep 3; done
dc ps --format '{{.Service}} {{.State}} {{.Health}}'
dc exec -T api python -m app.cli check-config
curl -sS --max-time 5 --resolve "$DOMAIN:$REH_HTTPS_PORT:127.0.0.1" "https://$DOMAIN:$REH_HTTPS_PORT/" -o /dev/null 2>/dev/null || true
for i in $(seq 1 20); do docker cp "$P-edge-1:/data/caddy/pki/authorities/local/root.crt" "$REH_DIR/edge-ca.crt" 2>/dev/null && break; sleep 2; done
SMOKE=("$PY" "$ROOT/deploy/rehearsal/smoke.py" --base "https://127.0.0.1:$REH_HTTPS_PORT" --host "$DOMAIN" --ca "$REH_DIR/edge-ca.crt" --state "$REH_DIR/state.json")
smoke() { "${SMOKE[0]}" "${SMOKE[1]}" "$1" "${SMOKE[@]:2}"; }

step "5. TLS edge"
smoke edge

step "6. operator provisioning (production has no demo accounts)"
OP_PHONE=9$(date +%s | tail -c 10)
OP=$(dc exec -T api python -m app.cli create-staff --role platform_admin --phone "$OP_PHONE" --name "Rehearsal Operator")
"$PY" - "$REH_DIR/state.json" "$OP_PHONE" "$OP" <<'EOF'
import json,sys,pathlib
p=pathlib.Path(sys.argv[1]); st=json.loads(p.read_text()) if p.exists() else {}
st["operator"]={"phone":sys.argv[2],"password":json.loads(sys.argv[3])["one_time_password"]}; p.write_text(json.dumps(st))
EOF
echo "PASS platform operator created by CLI"

step "7. farmer workflow through the edge (upload → worker → sandbox → S3)"
smoke farmer
dc run --rm --no-deps -T --entrypoint python migrate -c "
import boto3
c=boto3.client('s3',endpoint_url='https://s3.rehearsal.test',aws_access_key_id='$(sed -n 's/^MC_S3_ACCESS_KEY_ID=//p' "$REH_DIR/rehearsal.env")',aws_secret_access_key=open('/run/secrets/mc_s3_secret_access_key').read().strip(),region_name='ap-south-1')
objs=[o['Key'] for o in c.list_objects_v2(Bucket='maaducare-media').get('Contents',[])]
orig=[k for k in objs if k.startswith('objects/')]
sse={c.head_object(Bucket='maaducare-media',Key=k).get('ServerSideEncryption') for k in orig}
print('objects', len(objs), 'originals', len(orig), 'sse', sse)
assert len(orig)>=3 and sse=={'AES256'}, 'originals missing or not encrypted'
print('PASS originals stored in the bucket with SSE')"
docker logs "$P-media-sandbox-1" 2>&1 | tail -3

step "8. monitoring"
sleep 65   # one scrape + evaluation interval
TOKEN=$(cat $S/mc_metrics_token)
dc exec -T api python -c "
import urllib.request
r=urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:8000/api/internal/metrics',headers={'Authorization':'Bearer $TOKEN'}),timeout=5).read().decode()
m=dict(l.split(' ',1) for l in r.splitlines() if l.startswith('maaducare_'))
print({k:m.get(k) for k in ('maaducare_database_up','maaducare_redis_up','maaducare_media_stored','maaducare_sandbox_heartbeat_age_s','maaducare_backup_last_success_age_s')})
assert m['maaducare_database_up']=='1' and m['maaducare_redis_up']=='1' and float(m['maaducare_sandbox_heartbeat_age_s'])>=0
print('PASS metrics (sandbox heartbeat visible to the api)')"
dc exec -T prometheus wget -qO- 'http://127.0.0.1:9090/api/v1/query?query=up' | grep -q '"value":\[[0-9.]*,"1"\]' && echo "PASS prometheus scrapes the api"
dc exec -T prometheus wget -qO- 'http://127.0.0.1:9090/api/v1/rules' | "$PY" -c "
import json,sys; g=json.load(sys.stdin)['data']['groups'][0]['rules']
print('rules', len(g), 'health', {r['health'] for r in g}, 'firing', sorted(r['name'] for r in g if r['state']=='firing'))"

step "9. encrypted backup (database + media) and verify"
dc --profile ops run --rm -T backup
B=$(ls -1 "$REH_DIR/backups" | grep -E '^[0-9]{8}T' | tail -1)
dc --profile ops run --rm -T --entrypoint python backup -m app.cli backup-verify "/backups/$B"

step "10. isolated restore-test of that backup"
dc exec -T db psql -U maaducare -d maaducare -qc "DROP DATABASE IF EXISTS restore_check" -c "CREATE DATABASE restore_check"
RT_URL=$(sed 's#/maaducare$#/restore_check#' $S/mc_database_url)
dc --profile ops run --rm -T --entrypoint sh backup -c "python -m app.cli restore-test /backups/$B --target-db '$RT_URL' --target-storage /tmp/rt"

step "11. erasure after the backup, ledger exported off-host"
smoke erase
dc --profile ops run --rm -T -v "$REH_DIR/ledger:/ledger" --entrypoint python backup -m app.cli ledger-export /ledger
ls "$REH_DIR/ledger"

step "12. disaster recovery: NEW empty database + NEW empty bucket ← backup; ledger re-applied"
dc exec -T db psql -U maaducare -d maaducare -qc "DROP DATABASE IF EXISTS maaducare_dr" -c "CREATE DATABASE maaducare_dr"
DR_URL=$(sed 's#/maaducare$#/maaducare_dr#' $S/mc_database_url)
dc --profile ops run --rm -T -v "$REH_DIR/ledger:/ledger:ro" -e MC_DATABASE_URL_FILE= -e "MC_DATABASE_URL=$DR_URL" \
   -e MC_S3_BUCKET=maaducare-dr --entrypoint python backup -m app.cli restore-apply "/backups/$B" --confirm-empty-target --ledger-dir /ledger \
   | tee "$REH_DIR/restore-apply.json"
grep -q '"ok": true' "$REH_DIR/restore-apply.json"

step "13. switch the running stack to the recovered database + bucket, verify through the edge"
printf '%s' "$DR_URL" > $S/mc_database_url
sed -i.bak 's/^MC_S3_BUCKET=.*/MC_S3_BUCKET=maaducare-dr/' "$REH_DIR/rehearsal.env"
dc --profile monitoring up -d --force-recreate api worker
for i in $(seq 1 60); do [[ "$(docker inspect -f '{{.State.Health.Status}}' "$P-api-1" 2>/dev/null)" == healthy ]] && break; sleep 3; done
smoke after-restore
dc exec -T api python -m app.cli storage-reconcile | tail -5

step "REHEARSAL PASSED — stack left running; remove with: deploy/rehearsal/run.sh down"
