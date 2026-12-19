#!/usr/bin/env bash
# 신뢰하는 격리 서버 빌드만 사용한다. 임시 빌드에 키와 쿠키를 넣지 않는다.
set -eu
umask 077
: "${QKOK_BOOT_JAR:?큐콕 platform.jar 절대 경로를 지정하세요}"
[[ "$QKOK_BOOT_JAR" == /* && -f "$QKOK_BOOT_JAR" ]] || exit 2
source_dir=$(cd "$(dirname "$0")" && pwd)
work=$(mktemp -d /tmp/qkok-issuer.XXXXXXXX)
trap 'rm -rf -- "$work"' EXIT
cd "$work"
jar xf "$QKOK_BOOT_JAR" BOOT-INF/classes BOOT-INF/lib
cp_path='BOOT-INF/classes:BOOT-INF/lib/*'
javac --release 21 -encoding UTF-8 -proc:none -cp "$cp_path" -d . "$source_dir/DemoIssuer.java"
java -cp ".:$cp_path" com.team12.platform.common.security.DemoIssuer "$@"
