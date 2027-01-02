#!/usr/bin/env bash
# Rehearses a release on an EMPTY Linux machine with Docker: install the old version, fill it with made-up data, back it
# up, update, recreate the containers, prove the backup on a second server and go back to the old version.
#
#     sudo bash deploy/rehearsal.sh OLD_VERSION [RECORD.txt]      from a clean checkout of the new version
#
# Needs Docker with Compose, git, curl, Python 3.12 or newer and the PostgreSQL 17 client programs. It stops when this
# machine already holds a Dershane installation, and removes everything it created at the end.
set -euo pipefail

fail() { echo "HATA: $1" >&2; exit 1; }
step() { printf '\n== %s\n' "$1"; }

[ "$(id -u)" = 0 ] || fail 'Yükleme birimini okumak için root gerekir.'
cd "$(dirname "$0")/.."
[ -z "$(git status --porcelain)" ] || fail 'Çalışma ağacında kaydedilmemiş değişiklik var.'
old=$(git rev-parse --verify --quiet "${1:?Eski sürümü yazın}^{commit}") || fail 'Eski sürüm bulunamadı.'
new=$(git rev-parse HEAD)
record=${2:-/dev/null}
psql --version | grep -q ' 17\.' || fail 'PostgreSQL 17 istemcisi gerekir.'
[ -z "$(docker ps -aq --filter label=com.docker.compose.project=dershane)$(docker volume ls -q --filter name=dershane_)" ] \
    || fail 'Bu makinede bir Dershane kurulumu var. Provayı boş bir makinede yapın.'

umask 077
work=$(mktemp -d)
export RELEASE=old  # Compose refuses every command without it, also the clean-up.
compose() { docker compose -f compose.yaml -f "$work/servers.yaml" --env-file "$work/runtime.env" "$@"; }
finish() {
    code=$?
    if [ $code != 0 ]; then compose logs --tail 40 api web || true; fi
    compose --profile migration down --volumes --remove-orphans || true
    docker image rm dershane-api:old dershane-web:old dershane-api:new dershane-web:new || true
    git worktree remove --force "$work/old" || true
    rm -rf "$work"
    [ $code = 0 ] && echo 'PROVA GEÇTİ' || echo 'PROVA KALDI'
}
trap finish EXIT

# Two database servers. The second one plays the computer that a backup is proved on.
# The site gets a free local port from Docker instead of 80 and 443, which the machine may already use.
database='postgres:17.12-bookworm@sha256:c971265bf9c7e0a53d124a8d1d08ec8ced4d51476eba8ae119301a925f8b83f5'
owner=$(openssl rand -hex 16) application=$(openssl rand -hex 16)
cat > "$work/servers.yaml" <<YAML
services:
  first: &server
    image: $database
    environment: {POSTGRES_PASSWORD: $owner, POSTGRES_DB: dershane}
    ports: ["127.0.0.1:55432:5432"]
    networks: [app]
  second:
    <<: *server
    ports: ["127.0.0.1:55433:5432"]
  web:
    ports: !override ["127.0.0.1::443"]
YAML
settings() {  # settings SERVER: which database the application uses
    {
        cat "$work/keys.env"
        echo "SITE_ADDRESS=localhost"
        echo "DATABASE_URL=postgresql+asyncpg://dershane_app:$application@$1:5432/dershane"
        echo "MIGRATION_DATABASE_URL=postgresql+asyncpg://postgres:$owner@$1:5432/dershane"
    } > "$work/runtime.env"
}
for name in SECRET_KEY FERNET_KEY HMAC_INDEX_KEY ENCRYPTION_KEY; do
    echo "$name=$(openssl rand -base64 32 | tr '+/' '-_')"
done > "$work/keys.env"
settings first
export PGHOST=127.0.0.1 PGPORT=55432 PGUSER=postgres PGDATABASE=dershane PGPASSWORD="$owner"

wait_for() { for _ in $(seq 60); do "$@" > /dev/null 2>&1 && return; sleep 2; done; fail "Yanıt yok: $*"; }
use() {  # use VERSION: start this version and wait until it answers through the public address
    export RELEASE=$1
    compose up -d --no-build --pull never api web
    local port
    port=$(compose port web 443)  # A recreated container gets another port.
    site=https://localhost:${port##*:}
    wait_for compose cp web:/data/caddy/pki/authorities/local/root.crt "$work/ca.crt"
    wait_for curl -fsS --cacert "$work/ca.crt" "$site/ready"
}
migrate() { RELEASE=$1 compose run --rm migrate python -m alembic "${@:2}"; }
rehearsal() { "$work/venv/bin/python" deploy/rehearsal.py "$1" "$site" "$work/ca.crt" "$work/state.json"; }
backup() { "$work/venv/bin/python" deploy/backup.py "$@"; }

step 'Araçlar ve iki sürümün imajları'
python3 -m venv "$work/venv"
grep -E '^(cryptography|httpx)==' requirements.txt > "$work/tools.txt"
"$work/venv/bin/pip" install --quiet --disable-pip-version-check --only-binary=:all: -r "$work/tools.txt"
# Versions before this rehearsal keep the permissions of the checkout in the image. Their own user must read the code.
(umask 022 && git worktree add --quiet --detach "$work/old" "$old")
(cd "$work/old" && RELEASE=old docker compose --env-file "$work/runtime.env" build --quiet)
RELEASE=new REVISION=$new compose build --quiet api web

step 'Eski sürüm: boş veritabanına kurulum'
compose up -d --quiet-pull first second
for PGPORT in 55432 55433; do wait_for psql -X -c 'SELECT 1'; done
export PGPORT=55432
migrate old upgrade fb98e4a2173c
# Without a terminal \password reads the two lines from here.
printf '%s\n%s\n' "$application" "$application" | setsid --wait psql -X -q -v ON_ERROR_STOP=1 -f migrations/setup_runtime.sql
migrate old upgrade head
use old
rehearsal fill

step 'Site açıkken şifreli yedek'
mkdir "$work/backups" && touch "$work/backups/dershane-yedek-hedefi"
backup keys "$work/backup-key" > /dev/null
files=$(docker volume inspect --format '{{.Mountpoint}}' dershane_private_uploads)
backup take --files "$files" --to "$work/backups" --public "$work/backup-key/dershane-yedek.pub"

step 'Güncelleme'
RELEASE=old compose stop api
migrate new upgrade head
migrate new current --check-heads
use new
rehearsal check

step 'Konteynerler yeniden oluşturulur'
compose up -d --no-build --pull never --force-recreate api web
use new
rehearsal check

step 'Çalışan sürümün kimliği ve sınırları'
api=$(compose ps -q api)
[ "$(docker inspect --format '{{index .Config.Labels "org.opencontainers.image.revision"}}' "$api")" = "$new" ] \
    || fail 'Çalışan uygulama bu Git kaydından derlenmemiş.'
[ "$(docker exec "$api" id -u)" = 10001 ] || fail 'Uygulama ayrıcalıklı hesapla çalışıyor.'
[ -z "$(docker port "$api")" ] || fail 'Uygulamanın portu dışarı açık.'
if docker exec "$api" env | grep '^MIGRATION_DATABASE_URL=' > /dev/null; then fail 'Yönetici adresi uygulamaya geçmiş.'; fi
wait_for sh -c "docker inspect --format '{{.State.Health.Status}}' $api | grep -qx healthy"
{
    echo "git: $new"
    echo "önceki: $old"
    docker image inspect --format '{{index .RepoTags 0}} {{.Id}}' dershane-api:new dershane-web:new
} | tee "$record"

step 'Yedek ayrı sunucuda denenir'
PGPORT=55433 PGDATABASE=postgres backup verify --from "$work/backups" --private "$work/backup-key/dershane-yedek.key"

step 'Eski sürüme dönüş: yedek ikinci sunucuya açılır'
compose stop api
export PGPORT=55433
psql -X -q -v ON_ERROR_STOP=1 <<SQL
CREATE ROLE dershane_app LOGIN PASSWORD '$application' NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION NOINHERIT;
CREATE ROLE dershane_lookup NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION NOINHERIT;
REVOKE CONNECT, TEMPORARY ON DATABASE dershane FROM PUBLIC;
GRANT CONNECT ON DATABASE dershane TO dershane_app;
SQL
backup open --from "$work/backups" --private "$work/backup-key/dershane-yedek.key" --to "$work/opened"
pg_restore --single-transaction -d dershane "$work/opened/db.dump"
compose rm -f api
docker volume rm dershane_private_uploads
settings second
RELEASE=old compose create --no-build --pull never api
files=$(docker volume inspect --format '{{.Mountpoint}}' dershane_private_uploads)
cp -a "$work/opened/files/." "$files/"
chown -R 10001:10001 "$files"
use old
rehearsal check
