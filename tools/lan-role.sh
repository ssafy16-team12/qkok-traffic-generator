#!/usr/bin/env bash
# 큐콕 develop 06d5473의 load 설정을 LAN 출처로 실행한다. 초기에 상속한 앱 설정은 버린다.
set -eu
umask 077
if [[ $# != 1 || ! $1 =~ ^(api|chat|persister|classifier)$ ]]; then
    echo '사용법: bash tools/lan-role.sh api|chat|persister|classifier' >&2
    exit 2
fi
: "${QKOK_BOOT_JAR:?신뢰하는 큐콕 platform.jar 절대 경로를 지정하세요}"
[[ "$QKOK_BOOT_JAR" == /* && -f "$QKOK_BOOT_JAR" ]] || exit 2
home="$HOME/.qkok-demo/load"
cd "$home"
[[ ! -L "$home" && "$(stat -c %u:%a .)" == "$EUID:700" ]] || exit 2
issuer="$home/.qkok-demo-issuer"
origin=https://qkok-load.test:58443
for file in settings.env "$issuer/binding" "$issuer/verify.properties" "$issuer/public.json"; do
    [[ -f "$file" && ! -L "$file" && "$(stat -c %u:%a "$file")" == "$EUID:600" ]] || exit 2
done
mapfile -t binding < "$issuer/binding"
marker=$(docker exec qkok-demo-load-postgres-1 psql -X -v ON_ERROR_STOP=1 -U platform -d qkok_demo \
    -Atc 'SELECT instance FROM qkok_rehearsal.marker')
if [[ -z "$marker" || "${binding[0]-}" != "$marker" || "${binding[1]-}" != "$origin" ]]; then
    echo '부하 DB 표식과 LAN 발급 출처를 확인하세요.' >&2
    exit 2
fi

# DB 비밀번호는 정리된 셸 안에서 읽어 Java의 환경에만 전달한다.
echo "$1 PID $$"
exec env -i HOME="$HOME" PATH="$PATH" LANG=C.UTF-8 \
    SPRING_PROFILES_ACTIVE="$1" QKOK_BOOT_JAR="$QKOK_BOOT_JAR" \
    bash -eu <<'ROLE'
export SERVER_ADDRESS=127.0.0.1 FLYWAY_ENABLED=false GMS_ENABLED=false
export COUPON_STORAGE_ENABLED=false AWS_EC2_METADATA_DISABLED=true
export SPRING_CONFIG_LOCATION=classpath:/application.yml
export DB_URL=jdbc:postgresql://127.0.0.1:5432/qkok_demo DB_USERNAME=platform
export REDIS_HOST=127.0.0.1 REDIS_PORT=6379
while IFS='=' read -r key value; do
    case "$key" in
        DB_PASSWORD|REDIS_PASSWORD) [[ "$value" =~ ^[a-f0-9]{32}$ ]] || exit 2
            export "$key=$value" ;;
    esac
done < settings.env
[[ -n "${DB_PASSWORD:-}" && -n "${REDIS_PASSWORD:-}" ]] || exit 2
issuer="file:$PWD/.qkok-demo-issuer"
heap=768
case "$SPRING_PROFILES_ACTIVE" in
    api)
        export SERVER_PORT=58441
        export SPRING_CONFIG_ADDITIONAL_LOCATION="$issuer/verify.properties,$issuer/api-sign.properties"
        export QKOK_AUTH_GOOGLE_CLIENTID=unused-for-local-load
        export QKOK_AUTH_GOOGLE_CLIENTSECRET=unused-for-local-load ;;
    chat)
        export SERVER_PORT=58442 SERVER_TOMCAT_MAX_CONNECTIONS=13000
        export SPRING_CONFIG_ADDITIONAL_LOCATION="$issuer/verify.properties"
        export QKOK_CHAT_ALLOWEDORIGINS=https://qkok-load.test:58443
        heap=3072 ;;
    persister|classifier)
        export SPRING_MAIN_WEB_APPLICATION_TYPE=none SPRING_MAIN_KEEP_ALIVE=true ;;
esac
exec java -XX:ActiveProcessorCount=2 "-Xmx${heap}m" -jar "$QKOK_BOOT_JAR"
ROLE
