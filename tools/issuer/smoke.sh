#!/usr/bin/env bash
# 격리 DB에 등록한 회차와 합성 사용자 2명 필요. 실제 API가 신뢰하지 않는 임시 키로만 시험한다.
set -eu
umask 077
home=$(mktemp -d /tmp/qkok-issuer-test.XXXXXXXX)
trap 'rm -rf -- "$home"' EXIT
export JDK_JAVA_OPTIONS="-Duser.home=$home"
run=$(dirname "$0")/run.sh
take=${1:?촬영 회차 이름을 지정하세요}
bash "$run" init https://demo.example.invalid
[[ $(stat -c %a "$home/.qkok-demo-issuer") == 700 ]]
[[ $(stat -c %a "$home/.qkok-demo-issuer/private.pem") == 600 ]]
if bash "$run" init https://demo.example.invalid; then exit 1; fi
if bash "$run" issue "" 2; then exit 1; fi
out="$home/.qkok-demo-cookies.tsv"
[[ ! -e "$out" ]]
bash "$run" issue "$take" 2
[[ $(stat -c %a "$out") == 600 ]]
awk -F '\t' 'NR==1 {if(NF!=2) exit 1; next} NF!=3 || seen[$1]++ || token[$3]++ {exit 1} END {if(NR!=3) exit 1}' "$out"
if bash "$run" issue "$take" 1; then exit 1; fi
[[ $(wc -l < "$out") == 3 ]]
echo '격리 발급 테스트 통과'
